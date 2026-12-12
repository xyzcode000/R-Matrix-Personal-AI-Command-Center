from __future__ import annotations

import logging
import mimetypes
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import require_auth
from app.api.v1.memory import _item_payload as memory_item_payload
from app.core.config import get_settings
from app.core.errors import NotFoundError, RMatrixError, ValidationError
from app.db import get_db
from app.models.audit import AuditEvent
from app.models.auth import Session
from app.models.documents import Document
from app.repositories.audit import AuditEventRepository
from app.repositories.work import JobRepository
from app.repositories.documents import (
    ChunkEmbeddingRepository,
    DocumentChunkRepository,
    DocumentRepository,
)
from app.services.documents.answering import (
    DEFAULT_ASK_LIMIT,
    MAX_ASK_LIMIT,
    answer_question,
)
from app.services.documents.indexing import reindex_owner, semantic_index_map
from app.services.documents.processor import process_document
from app.services.documents.retrieval import search_documents
from app.services.documents.storage import delete_file, save_upload
from app.services.memory.extractor import (
    DOCUMENT_EXTRACTION_PROMPT,
    extract_memory_candidates,
)

logger = logging.getLogger("r_matrix.api.documents")

settings = get_settings()

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])

MAX_UPLOAD_BYTES = settings.max_file_size_mb * 1024 * 1024
# libmagic needs only the header; sniffing a slice avoids copying whole files.
MAGIC_SNIFF_BYTES = 4096
DEFAULT_PAGE_LIMIT = 50
MAX_CHUNKS_FOR_PAGE_MAP = 10_000
# One bulk request is bounded so a single call cannot hold the database long.
MAX_BULK_DELETE = 100
# How much document text the M4 extractor reads when suggesting memory.
MAX_SUGGEST_TEXT_CHARS = 6000
MIN_SUGGEST_TEXT_CHARS = 20
GENERIC_MIME_TYPES = {
    "",
    "application/octet-stream",
    "application/zip",
    "application/x-zip-compressed",
}


class DocumentStateError(RMatrixError):
    """A request that is valid but wrong for the document's current status."""

    code = "invalid_document_state"
    status_code = 400
    default_message = "The document is not in a state that allows this action."


class DocumentSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    document_id: int | None = None
    limit: int = Field(default=5, ge=1, le=50)


class DocumentAskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    document_ids: list[int] | None = None
    limit: int = Field(default=DEFAULT_ASK_LIMIT, ge=1, le=MAX_ASK_LIMIT)


class BulkDeleteRequest(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=MAX_BULK_DELETE)


def _iso(value) -> str | None:
    return f"{value.isoformat()}Z" if value is not None else None


def _document_payload(
    document: Document,
    semantic_index: str | None = None,
    has_ocr: bool | None = None,
) -> dict:
    return {
        "id": document.id,
        "filename": document.filename,
        "display_name": document.display_name,
        "mime_type": document.mime_type,
        "file_size": document.file_size,
        "checksum": document.checksum,
        "status": document.status,
        "page_count": document.page_count,
        "chunk_count": document.chunk_count,
        "error_message": document.error_message,
        # "ready", "partial" or "pending" for the current embedding model.
        "semantic_index": semantic_index or "pending",
        # True if any chunk came from OCR; None for documents indexed before
        # the flag existed, where the old chunks cannot say.
        "has_ocr": has_ocr,
        "created_at": _iso(document.created_at),
        "deleted_at": _iso(document.deleted_at),
    }


async def _index_flags(db: AsyncSession, owner_id: int, documents: list[Document]):
    """Semantic index and OCR state for a batch of documents, in two queries."""
    if not documents:
        # An empty page needs no counts; skip both queries.
        return {}, {}
    identifiers = [document.id for document in documents]
    statuses = await semantic_index_map(db, owner_id, documents)
    ocr_flags = await DocumentChunkRepository().ocr_flags_by_document(
        db, owner_id, identifiers
    )
    return statuses, ocr_flags


def _chunk_payload(chunk) -> dict:
    return {
        "id": chunk.id,
        "document_id": chunk.document_id,
        "page_number": chunk.page_number,
        "chunk_index": chunk.chunk_index,
        "content": chunk.content,
        "char_count": chunk.char_count,
        "section_hint": chunk.section_hint,
        "index_status": chunk.index_status,
    }


def _detect_mime(filename: str, content: bytes) -> str:
    """libmagic first, then the filename extension.

    OOXML files are zip containers, so libmagic often reports
    application/zip; in that case the extension is the better answer.
    """
    detected = ""
    try:
        import magic

        detected = magic.from_buffer(content[:MAGIC_SNIFF_BYTES], mime=True) or ""
    except Exception as exc:  # noqa: BLE001 - fall back to the filename
        logger.warning("MIME detection failed: %s", type(exc).__name__)
        detected = ""

    guessed = (mimetypes.guess_type(filename or "")[0] or "").lower()
    if detected.lower() in GENERIC_MIME_TYPES and guessed:
        return guessed
    return (detected or guessed or "application/octet-stream").lower()


def _kick_job_worker(request: Request) -> None:
    """Ask the job worker for one poll, so processing starts now.

    The job is already committed, so a missing worker is not a failure: the
    next poll picks it up and the upload still returns at once.
    """
    worker = getattr(request.app.state, "job_worker", None)
    if worker is not None:
        worker.kick()


@router.post("/upload", status_code=202)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    display_name: str | None = Form(default=None),
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Store the file, queue processing and answer at once.

    Extraction can take seconds (OCR especially), so it runs as a durable job
    instead of inside this request. 202 means accepted, not finished: the
    status is "processing" until the job marks the document ready or failed.
    """
    # Read one byte past the limit so an oversized file is rejected before any
    # of it is written to disk.
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValidationError(f"File exceeds {settings.max_file_size_mb}MB limit.")
    if not content:
        raise ValidationError("Uploaded file is empty.")

    filename = Path((file.filename or "upload")).name
    mime_type = _detect_mime(filename, content)

    repository = DocumentRepository()
    document = Document(
        owner_id=auth.owner_id,
        filename=filename,
        display_name=(display_name or filename)[:255],
        mime_type=mime_type,
        file_size=len(content),
        checksum="",
        storage_path="",
        status="uploaded",
    )
    await repository.create(db, document)
    await db.commit()

    try:
        storage_path, checksum = await save_upload(
            auth.owner_id, document.id, filename, content
        )
    except ValidationError:
        # Nothing was written, so the placeholder row must not survive.
        await repository.delete(db, document)
        await db.commit()
        raise

    document.storage_path = str(storage_path)
    document.checksum = checksum
    document.status = "processing"
    job = await JobRepository().enqueue(
        db,
        "process_document",
        {"document_id": document.id, "owner_id": auth.owner_id},
        owner_id=auth.owner_id,
        # A file that cannot be read will not read better on a second try.
        max_attempts=1,
    )
    await db.commit()

    _kick_job_worker(request)
    logger.info("Document queued: id=%s job=%s", document.id, job.id)

    return {
        "id": document.id,
        "filename": document.filename,
        "display_name": document.display_name,
        "status": document.status,
        "page_count": document.page_count,
        "chunk_count": document.chunk_count,
        "file_size": document.file_size,
        "mime_type": document.mime_type,
        "job_id": job.id,
    }


@router.get("")
async def list_documents(
    status: str | None = None,
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    rows = await DocumentRepository().get_by_owner(
        db, auth.owner_id, status=status, limit=limit, offset=offset
    )
    statuses, ocr_flags = await _index_flags(db, auth.owner_id, rows)
    return [
        _document_payload(
            row, statuses.get(row.id, "pending"), ocr_flags.get(row.id)
        )
        for row in rows
    ]


@router.get("/{document_id}")
async def get_document(
    document_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    document = await DocumentRepository().get_by_id_and_owner(
        db, document_id, auth.owner_id
    )
    if document is None:
        raise NotFoundError("Document not found.")
    statuses, ocr_flags = await _index_flags(db, auth.owner_id, [document])
    return _document_payload(
        document, statuses.get(document.id, "pending"), ocr_flags.get(document.id)
    )


@router.get("/{document_id}/chunks")
async def list_chunks(
    document_id: int,
    page: int | None = Query(default=None, ge=1),
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    document = await DocumentRepository().get_by_id_and_owner(
        db, document_id, auth.owner_id
    )
    if document is None:
        raise NotFoundError("Document not found.")

    repository = DocumentChunkRepository()
    if page is not None:
        rows = await repository.get_by_page(db, document_id, page)
        rows = rows[offset : offset + limit]
    else:
        rows = await repository.get_by_document(
            db, document_id, limit=limit, offset=offset
        )
    return [_chunk_payload(row) for row in rows]


@router.get("/{document_id}/pages")
async def list_pages(
    document_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    document = await DocumentRepository().get_by_id_and_owner(
        db, document_id, auth.owner_id
    )
    if document is None:
        raise NotFoundError("Document not found.")

    rows = await DocumentChunkRepository().get_by_document(
        db, document_id, limit=MAX_CHUNKS_FOR_PAGE_MAP
    )
    counts: dict[int | None, int] = {}
    for row in rows:
        counts[row.page_number] = counts.get(row.page_number, 0) + 1

    return [
        {"page": page_number, "chunk_count": counts[page_number]}
        for page_number in sorted(counts, key=lambda value: (value is None, value or 0))
    ]


@router.post("/{document_id}/retry")
async def retry_document(
    document_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    document = await DocumentRepository().get_by_id_and_owner(
        db, document_id, auth.owner_id
    )
    if document is None:
        raise NotFoundError("Document not found.")
    if document.status != "failed":
        raise DocumentStateError("Only a failed document can be retried.")

    await process_document(document.id, auth.owner_id, db)
    await db.refresh(document)
    statuses, ocr_flags = await _index_flags(db, auth.owner_id, [document])
    return _document_payload(
        document, statuses.get(document.id, "pending"), ocr_flags.get(document.id)
    )


async def _write_audit(
    db: AsyncSession,
    actor: str,
    action: str,
    resource: str | None,
    detail: str | None = None,
) -> None:
    """One audit row in its own transaction; never fails the caller.

    ``detail`` carries ids and counts only: never a filename or document text.
    """
    try:
        await AuditEventRepository().create(
            db,
            AuditEvent(
                actor=actor,
                action=action,
                resource=resource,
                outcome="success",
                detail=detail,
            ),
        )
        await db.commit()
    except Exception:  # noqa: BLE001 - audit must never undo the work
        await db.rollback()
        logger.warning("Audit event could not be written: action=%s", action)


async def _hard_delete_document(
    db: AsyncSession, owner_id: int, document: Document
) -> None:
    """Remove vectors, chunks, the row and the stored file. Not reversible.

    Vectors go first because their delete finds chunks through a subquery.
    The file is removed after the commit, so a missing file cannot leave a
    half-deleted document behind.
    """
    storage_path = document.storage_path
    document_id = document.id

    await ChunkEmbeddingRepository().delete_by_document(db, document_id)
    await DocumentChunkRepository().delete_by_document(db, document_id)
    await DocumentRepository().delete(db, document)
    await db.commit()

    if storage_path:
        await delete_file(storage_path)
    logger.info("Document permanently deleted: id=%s owner=%s", document_id, owner_id)


@router.delete("/{document_id}")
async def delete_document(
    document_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Delete one document for good: rows, vectors and the stored file.

    M5 soft-deleted instead. The owner asked for real deletion that frees disk
    space, so the row is now removed rather than flagged.
    """
    document = await DocumentRepository().get_by_id_and_owner(
        db, document_id, auth.owner_id
    )
    if document is None:
        raise NotFoundError("Document not found.")

    await _hard_delete_document(db, auth.owner_id, document)
    await _write_audit(
        db,
        f"owner:{auth.owner_id}",
        "document_deleted",
        f"document:{document_id}",
        detail="permanent=true",
    )

    return {"deleted": True, "permanent": True}


@router.post("/bulk-delete")
async def bulk_delete_documents(
    payload: BulkDeleteRequest,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Permanently delete up to 100 owned documents in one request.

    Ids of other owners and unknown ids are reported as not found, so a caller
    learns nothing about documents that are not theirs. One failed document
    never aborts the batch.
    """
    ids = list(dict.fromkeys(payload.ids))
    documents = await DocumentRepository().get_many_by_ids(db, auth.owner_id, ids)
    found = {document.id for document in documents}

    deleted: list[int] = []
    failed: list[int] = []
    for document in documents:
        try:
            await _hard_delete_document(db, auth.owner_id, document)
            deleted.append(document.id)
        except Exception as exc:  # noqa: BLE001 - keep going through the batch
            await db.rollback()
            failed.append(document.id)
            logger.warning(
                "Bulk delete failed for document: id=%s error=%s",
                document.id,
                type(exc).__name__,
            )

    not_found = [identifier for identifier in ids if identifier not in found]

    await _write_audit(
        db,
        f"owner:{auth.owner_id}",
        "documents_bulk_deleted",
        "documents",
        detail=(
            f"count={len(deleted)} failed={len(failed)} "
            f"ids={','.join(str(value) for value in deleted)}"
        ),
    )

    return {"deleted": deleted, "not_found": not_found, "failed": failed}


@router.post("/{document_id}/suggest-memory")
async def suggest_document_memory(
    document_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    """Propose memory items from a document's text.

    Every proposal is PENDING: nothing reaches the prompt until the owner
    approves it in the memory review list.
    """
    document = await DocumentRepository().get_by_id_and_owner(
        db, document_id, auth.owner_id
    )
    if document is None:
        raise NotFoundError("Document not found.")

    chunks = await DocumentChunkRepository().get_by_document(
        db, document_id, limit=MAX_CHUNKS_FOR_PAGE_MAP
    )
    text = ""
    for chunk in chunks:
        text += f"{(chunk.content or '').strip()}\n"
        if len(text) >= MAX_SUGGEST_TEXT_CHARS:
            break
    text = text[:MAX_SUGGEST_TEXT_CHARS].strip()

    if len(text) < MIN_SUGGEST_TEXT_CHARS:
        raise DocumentStateError(
            "The document has no readable text to suggest memory from."
        )

    items = await extract_memory_candidates(
        document.id,
        [{"role": "document", "content": text}],
        auth.owner_id,
        db,
        source_type="document",
        prompt_template=DOCUMENT_EXTRACTION_PROMPT,
    )
    logger.info(
        "Document memory suggestion: document=%s pending=%s",
        document.id,
        len(items),
    )
    return [memory_item_payload(item) for item in items]


@router.post("/reindex")
async def reindex_documents(
    document_id: int | None = Query(default=None, ge=1),
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Embed every chunk that has no vector for the current model.

    Needed for documents uploaded before M9.5 and for a fresh embedding model.
    A missing model is not an error: the counts show 0 embedded and the
    documents stay searchable by keyword.
    """
    if document_id is not None:
        document = await DocumentRepository().get_by_id_and_owner(
            db, document_id, auth.owner_id
        )
        if document is None:
            raise NotFoundError("Document not found.")

    counts = await reindex_owner(db, auth.owner_id, document_id=document_id)
    logger.info(
        "Reindex: owner=%s embedded=%s failed=%s",
        auth.owner_id,
        counts["embedded"],
        counts["failed"],
    )
    return counts


@router.post("/search")
async def search_document_chunks(
    payload: DocumentSearchRequest,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    return await search_documents(
        auth.owner_id,
        payload.query,
        db,
        document_id=payload.document_id,
        limit=payload.limit,
    )


@router.post("/ask")
async def ask_documents(
    payload: DocumentAskRequest,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Answer a question from this owner's documents, with citations.

    A value in the answer that is not in the cited text makes the answer
    ``grounded = false`` and is named in ``warnings``.
    """
    result = await answer_question(
        auth.owner_id,
        payload.question,
        db,
        document_ids=payload.document_ids,
        limit=payload.limit,
    )
    logger.info(
        "Ask: owner=%s grounded=%s citations=%s",
        auth.owner_id,
        result["grounded"],
        len(result["citations"]),
    )
    return result
