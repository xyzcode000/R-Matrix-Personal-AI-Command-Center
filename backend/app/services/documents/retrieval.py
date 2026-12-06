from __future__ import annotations

import logging
import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.documents import DocumentChunk
from app.repositories.documents import DocumentChunkRepository, DocumentRepository

logger = logging.getLogger("r_matrix.documents.retrieval")

KEYWORD_MIN_LENGTH = 4
PER_KEYWORD_LIMIT = 10
DEFAULT_RESULT_LIMIT = 5
DEFAULT_CONTEXT_LIMIT = 3

_WORD_RE = re.compile(r"[a-z0-9]+")


def _keywords(query: str) -> list[str]:
    """Distinct lowercase words longer than three characters, in order."""
    seen: list[str] = []
    for word in _WORD_RE.findall((query or "").lower()):
        if len(word) >= KEYWORD_MIN_LENGTH and word not in seen:
            seen.append(word)
    return seen


async def search_documents(
    owner_id: int,
    query: str,
    db_session: AsyncSession,
    document_id: int | None = None,
    limit: int = DEFAULT_RESULT_LIMIT,
) -> list[dict]:
    """Chunks matching a query, best first, each with its citation.

    Text search only; never raises, because a retrieval problem must not break
    the chat turn that asked for context.
    """
    try:
        keywords = _keywords(query)
        if not keywords:
            return []

        chunk_repository = DocumentChunkRepository()
        found: dict[int, DocumentChunk] = {}
        for keyword in keywords:
            rows = await chunk_repository.search_content(
                db_session,
                owner_id,
                keyword,
                document_id=document_id,
                limit=PER_KEYWORD_LIMIT,
            )
            for row in rows:
                found.setdefault(row.id, row)

        if not found:
            return []

        document_repository = DocumentRepository()
        names: dict[int, str] = {}
        for document_key in {row.document_id for row in found.values()}:
            document = await document_repository.get_by_id_and_owner(
                db_session, document_key, owner_id
            )
            names[document_key] = (
                document.display_name
                if document is not None
                else f"document {document_key}"
            )

        scored = []
        for chunk in found.values():
            content = (chunk.content or "").lower()
            score = sum(1 for keyword in keywords if keyword in content)
            scored.append((score, chunk))

        scored.sort(key=lambda pair: (-pair[0], pair[1].document_id, pair[1].chunk_index))

        return [
            {
                "chunk_id": chunk.id,
                "document_id": chunk.document_id,
                "document_name": names.get(chunk.document_id, ""),
                "page_number": chunk.page_number,
                "chunk_index": chunk.chunk_index,
                "content": chunk.content,
                "section_hint": chunk.section_hint,
                "score": score,
            }
            for score, chunk in scored[: max(0, limit)]
        ]
    except Exception as exc:  # noqa: BLE001 - retrieval is best effort
        logger.warning("Document retrieval failed: %s", type(exc).__name__)
        return []


async def build_document_context(
    owner_id: int,
    query: str,
    db_session: AsyncSession,
    document_id: int | None = None,
    limit: int = DEFAULT_CONTEXT_LIMIT,
) -> str:
    """Prompt block of grounded excerpts, each labelled with its source page."""
    try:
        results = await search_documents(
            owner_id, query, db_session, document_id=document_id, limit=limit
        )
        if not results:
            return ""

        return "Relevant document excerpts:\n" + "\n---\n".join(
            f"[{result['document_name']}, page {result['page_number']}]\n"
            f"{result['content']}"
            for result in results
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Document context build failed: %s", type(exc).__name__)
        return ""
