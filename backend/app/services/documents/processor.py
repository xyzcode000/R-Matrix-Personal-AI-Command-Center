from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditEvent
from app.repositories.audit import AuditEventRepository
from app.repositories.documents import (
    ChunkEmbeddingRepository,
    DocumentChunkRepository,
    DocumentRepository,
)
from app.services.documents.chunker import chunk_pages
from app.services.documents.extractors import get_extractor
from app.services.documents.indexing import index_chunks

logger = logging.getLogger("r_matrix.documents.processor")

# Fewer than this much text across all pages means extraction effectively failed.
MIN_EXTRACTED_CHARS = 10
CHUNK_COMMIT_BATCH = 50


async def _record_audit(
    db_session: AsyncSession,
    document_id: int,
    outcome: str,
    detail: str,
) -> None:
    try:
        await AuditEventRepository().create(
            db_session,
            AuditEvent(
                actor="system",
                action="document_processed",
                resource=f"document:{document_id}",
                outcome=outcome,
                detail=detail[:500],
            ),
        )
        await db_session.commit()
    except Exception:  # noqa: BLE001 - audit is best effort
        await db_session.rollback()
        logger.warning(
            "Audit event could not be written: action=document_processed"
        )


async def process_document(
    document_id: int,
    owner_id: int,
    db_session: AsyncSession,
) -> bool:
    """Extract, chunk and index one uploaded document.

    Never raises: a failure marks the document "failed" with a short reason so
    the owner can retry. Returns True when the document ended "ready", False
    otherwise, so a background job can record the outcome. File content,
    extracted text and chunk text are never logged — only ids, counts and
    exception types.
    """
    documents = DocumentRepository()
    document = await documents.get_by_id_and_owner(
        db_session, document_id, owner_id
    )
    if document is None:
        logger.error(
            "Document processing skipped: document not found (id=%s).", document_id
        )
        return False

    await documents.mark_processing(db_session, document)
    await db_session.commit()

    outcome = "failure"
    detail = ""
    succeeded = False

    try:
        path = Path(document.storage_path)
        extractor = get_extractor(document.mime_type, path)
        if extractor is None:
            raise ValueError("Unsupported format.")

        # Extraction is blocking (OCR especially). Run it in a worker thread so
        # a long document never freezes the event loop that serves HTTP.
        pages = await asyncio.to_thread(extractor, path)
        total_text = sum(len(page.get("text") or "") for page in pages)
        if total_text < MIN_EXTRACTED_CHARS:
            raise ValueError("No text could be extracted from document.")

        chunks = chunk_pages(pages, document.id, owner_id)
        if not chunks:
            raise ValueError("Chunking produced no output.")

        chunk_repository = DocumentChunkRepository()
        for position, chunk in enumerate(chunks, start=1):
            await chunk_repository.create(db_session, chunk)
            if position % CHUNK_COMMIT_BATCH == 0:
                await db_session.commit()
        await db_session.commit()

        for chunk in chunks:
            await chunk_repository.mark_indexed(db_session, chunk)
        await db_session.commit()

        # Keyword search works from here on. Vectors are a best-effort upgrade:
        # an offline Ollama or a missing model leaves the document "ready" and
        # the API reports semantic_index="pending".
        await index_chunks(
            db_session, owner_id, document.display_name, chunks
        )

        page_count = max((page.get("page") or 0) for page in pages) or 1
        await documents.mark_ready(
            db_session,
            document,
            page_count=page_count,
            chunk_count=len(chunks),
        )
        await db_session.commit()

        outcome = "success"
        succeeded = True
        detail = f"chunks={len(chunks)}"
        logger.info(
            "Document processed: id=%s pages=%s chunks=%s",
            document.id,
            page_count,
            len(chunks),
        )

    except Exception as exc:  # noqa: BLE001 - a bad file must never crash us
        error_text = f"{type(exc).__name__}: {str(exc)[:200]}"
        logger.warning(
            "Document processing failed: id=%s error=%s", document_id, error_text
        )
        await db_session.rollback()

        # Drop anything a partially committed batch left behind so a retry
        # cannot produce duplicate chunks.
        try:
            # Vectors first: their delete finds chunks through a subquery.
            await ChunkEmbeddingRepository().delete_by_document(
                db_session, document_id
            )
            await DocumentChunkRepository().delete_by_document(
                db_session, document_id
            )
            await db_session.commit()
        except Exception:  # noqa: BLE001
            await db_session.rollback()

        document = await documents.get_by_id_and_owner(
            db_session, document_id, owner_id
        )
        if document is not None:
            await documents.mark_failed(db_session, document, error_text)
            await db_session.commit()
        detail = error_text

    await _record_audit(db_session, document_id, outcome, detail)
    return succeeded
