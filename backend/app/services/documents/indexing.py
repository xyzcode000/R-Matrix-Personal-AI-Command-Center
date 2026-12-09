from __future__ import annotations

import logging
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ServiceUnavailableError
from app.models.documents import Document, DocumentChunk
from app.repositories.documents import ChunkEmbeddingRepository, DocumentChunkRepository
from app.services.ai.ollama_provider import OllamaProvider
from app.services.documents.vectors import encode

logger = logging.getLogger("r_matrix.documents.indexing")

settings = get_settings()

# Status values reported by the document API.
SEMANTIC_READY = "ready"
SEMANTIC_PARTIAL = "partial"
SEMANTIC_PENDING = "pending"

COMMIT_BATCH = 32


def chunk_embedding_text(document_name: str, chunk: DocumentChunk) -> str:
    """Text fed to the embedding model for one chunk.

    The document name and page are part of the text so a short document whose
    body is only an identifier still matches a question about its title.
    """
    page = chunk.page_number if chunk.page_number is not None else 1
    return f"Document: {document_name}\nPage {page}\n{chunk.content}"


def _provider() -> OllamaProvider:
    return OllamaProvider()


async def embed_texts(texts: Sequence[str]) -> list[list[float]]:
    """Vectors for texts, raising ServiceUnavailableError when Ollama cannot do it."""
    if not texts:
        return []
    return await _provider().embed(list(texts))


async def index_chunks(
    db_session: AsyncSession,
    owner_id: int,
    document_name: str,
    chunks: Sequence[DocumentChunk],
    model: str | None = None,
) -> str:
    """Store a vector for each chunk of a document.

    Never raises: a missing model or an offline Ollama leaves the document
    searchable by keyword and reports SEMANTIC_PENDING, so the upload itself
    still succeeds.
    """
    if not chunks:
        return SEMANTIC_PENDING

    model_name = model or settings.embedding_model
    repository = ChunkEmbeddingRepository()
    saved = 0

    try:
        # Ollama takes a batch, and embed() already splits it into groups of 16.
        vectors = await embed_texts(
            [chunk_embedding_text(document_name, chunk) for chunk in chunks]
        )
        for position, (chunk, vector) in enumerate(zip(chunks, vectors, strict=False), 1):
            raw, dim = encode(vector)
            await repository.upsert(
                db_session,
                chunk_id=chunk.id,
                owner_id=owner_id,
                model=model_name,
                dim=dim,
                vector=raw,
            )
            saved += 1
            if position % COMMIT_BATCH == 0:
                await db_session.commit()
        await db_session.commit()
    except ServiceUnavailableError as exc:
        await db_session.rollback()
        logger.info(
            "Semantic index pending: document_id=%s reason=%s",
            chunks[0].document_id if chunks else None,
            exc.message[:80],
        )
        return SEMANTIC_PARTIAL if saved else SEMANTIC_PENDING
    except Exception as exc:  # noqa: BLE001 - indexing must never fail an upload
        await db_session.rollback()
        logger.warning(
            "Semantic index failed: document_id=%s error=%s",
            chunks[0].document_id if chunks else None,
            type(exc).__name__,
        )
        return SEMANTIC_PARTIAL if saved else SEMANTIC_PENDING

    logger.info(
        "Semantic index stored: document_id=%s chunks=%s model=%s",
        chunks[0].document_id if chunks else None,
        saved,
        model_name,
    )
    return SEMANTIC_READY


async def semantic_index_map(
    db_session: AsyncSession,
    owner_id: int,
    documents: Sequence[Document],
    model: str | None = None,
) -> dict[int, str]:
    """Per document: "ready", "partial" or "pending" for the current model."""
    model_name = model or settings.embedding_model
    if not documents:
        return {}

    counts = await ChunkEmbeddingRepository().count_by_document(
        db_session,
        owner_id,
        model_name,
        [document.id for document in documents],
    )

    statuses: dict[int, str] = {}
    for document in documents:
        stored = counts.get(document.id, 0)
        expected = document.chunk_count or stored
        if stored <= 0:
            statuses[document.id] = SEMANTIC_PENDING
        elif stored >= expected:
            statuses[document.id] = SEMANTIC_READY
        else:
            statuses[document.id] = SEMANTIC_PARTIAL
    return statuses


async def reindex_owner(
    db_session: AsyncSession,
    owner_id: int,
    document_id: int | None = None,
    model: str | None = None,
) -> dict:
    """Embed every live chunk that has no vector for the current model."""
    model_name = model or settings.embedding_model
    chunks = await DocumentChunkRepository().get_live_by_owner(
        db_session, owner_id, document_id=document_id, limit=5000
    )
    existing = await ChunkEmbeddingRepository().get_by_chunk_ids(
        db_session, [chunk.id for chunk in chunks], model_name
    )
    missing = [chunk for chunk in chunks if chunk.id not in existing]

    names: dict[int, str] = {}
    embedded = 0
    failed = 0

    # embed() bills one call per batch of 16, so group by document to keep the
    # title prefix correct without a lookup per chunk.
    for chunk in missing:
        if chunk.document_id not in names:
            document = await db_session.get(Document, chunk.document_id)
            names[chunk.document_id] = (
                document.display_name if document is not None else "document"
            )

    batch_size = 16
    for start in range(0, len(missing), batch_size):
        batch = missing[start : start + batch_size]
        try:
            vectors = await embed_texts(
                [chunk_embedding_text(names[chunk.document_id], chunk) for chunk in batch]
            )
        except Exception as exc:  # noqa: BLE001 - report, never raise
            logger.info(
                "Reindex stopped: reason=%s remaining=%s",
                type(exc).__name__,
                len(missing) - embedded,
            )
            failed = len(missing) - embedded
            break

        repository = ChunkEmbeddingRepository()
        for chunk, vector in zip(batch, vectors, strict=False):
            raw, dim = encode(vector)
            await repository.upsert(
                db_session,
                chunk_id=chunk.id,
                owner_id=owner_id,
                model=model_name,
                dim=dim,
                vector=raw,
            )
            embedded += 1
        await db_session.commit()

    return {
        "model": model_name,
        "scanned": len(chunks),
        "already_indexed": len(existing),
        "embedded": embedded,
        "failed": failed,
    }
