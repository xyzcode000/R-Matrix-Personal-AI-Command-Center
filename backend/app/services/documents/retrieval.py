from __future__ import annotations

import logging
import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.documents import DocumentChunk
from app.repositories.documents import (
    ChunkEmbeddingRepository,
    DocumentChunkRepository,
    DocumentRepository,
)
from app.services.documents.vectors import cosine_scores, decode

logger = logging.getLogger("r_matrix.documents.retrieval")

settings = get_settings()

KEYWORD_MIN_LENGTH = 4
PER_KEYWORD_LIMIT = 10
DEFAULT_RESULT_LIMIT = 5
DEFAULT_CONTEXT_LIMIT = 3
# Standard reciprocal rank fusion constant: each list contributes
# 1 / (RRF_K + rank), so one strong hit in either list still wins.
RRF_K = 60

_WORD_RE = re.compile(r"[a-z0-9]+")


class SearchResults(list):
    """A list of result dicts that also says how the search was done.

    ``mode`` is "hybrid" (meaning-based plus keyword) or "keyword" (embeddings
    were unavailable, so the answer rests on words only).
    """

    def __init__(self, rows: list[dict] | None = None, mode: str = "keyword") -> None:
        super().__init__(rows or [])
        self.mode = mode

    @property
    def used_semantic(self) -> bool:
        return self.mode == "hybrid"


def _keywords(query: str) -> list[str]:
    """Distinct lowercase words longer than three characters, in order."""
    seen: list[str] = []
    for word in _WORD_RE.findall((query or "").lower()):
        if len(word) >= KEYWORD_MIN_LENGTH and word not in seen:
            seen.append(word)
    return seen


async def _query_vector(query: str) -> list[float] | None:
    """The question's embedding, or None when Ollama cannot provide one."""
    try:
        # Imported here so a broken provider import cannot break keyword search.
        from app.services.documents.indexing import embed_texts

        vectors = await embed_texts([query])
        if vectors and vectors[0]:
            return vectors[0]
    except Exception as exc:  # noqa: BLE001 - keyword search must still run
        logger.info("Semantic search unavailable: %s", type(exc).__name__)
    return None


async def _semantic_matches(
    owner_id: int,
    query: str,
    db_session: AsyncSession,
    document_ids: list[int] | None,
) -> tuple[list[tuple[float, DocumentChunk]], bool]:
    """Chunks above the score floor, best first, plus whether search ran.

    The second value is True when embeddings were available, even if nothing
    passed the floor; it is False only when the model could not be reached.
    """
    vector = await _query_vector(query)
    if vector is None:
        return [], False

    pairs = await ChunkEmbeddingRepository().list_owner_vectors(
        db_session,
        owner_id,
        settings.embedding_model,
        document_ids=document_ids,
    )
    if not pairs:
        return [], True

    candidates = [decode(embedding.vector) for embedding, _chunk in pairs]
    scores = cosine_scores(vector, candidates)

    scored = [
        (score, chunk)
        for score, (_embedding, chunk) in zip(scores, pairs, strict=False)
        if score >= settings.semantic_min_score
    ]
    scored.sort(key=lambda pair: (-pair[0], pair[1].document_id, pair[1].chunk_index))
    return scored[: settings.retrieval_top_k], True


async def _keyword_matches(
    owner_id: int,
    keywords: list[str],
    db_session: AsyncSession,
    document_ids: list[int] | None,
) -> list[tuple[int, DocumentChunk]]:
    """Chunks containing at least one keyword, most keyword hits first."""
    if not keywords:
        return []

    repository = DocumentChunkRepository()
    found: dict[int, DocumentChunk] = {}
    # One query per document filter keeps the SQL simple; the filters are few.
    for target in document_ids or [None]:
        for keyword in keywords:
            rows = await repository.search_content(
                db_session,
                owner_id,
                keyword,
                document_id=target,
                limit=PER_KEYWORD_LIMIT,
            )
            for row in rows:
                found.setdefault(row.id, row)

    scored = []
    for chunk in found.values():
        content = (chunk.content or "").lower()
        hits = sum(1 for keyword in keywords if keyword in content)
        scored.append((hits, chunk))

    scored.sort(key=lambda pair: (-pair[0], pair[1].document_id, pair[1].chunk_index))
    return scored


async def search_documents(
    owner_id: int,
    query: str,
    db_session: AsyncSession,
    document_id: int | None = None,
    limit: int = DEFAULT_RESULT_LIMIT,
    document_ids: list[int] | None = None,
) -> SearchResults:
    """Chunks matching a query, best first, each with its citation.

    Two ranked lists are built (cosine similarity above the score floor, and
    keyword matches) and merged with reciprocal rank fusion, so a chunk that
    both found is ranked above one that only one found. When embeddings are
    unavailable the result falls back to keyword only and ``mode`` says so.

    Never raises: a retrieval problem must not break the chat turn that asked
    for context.
    """
    try:
        keywords = _keywords(query)
        targets = [document_id] if document_id is not None else document_ids

        # No chunks means nothing to search. Check before calling the embedding
        # model so an empty vault never pays for an external call.
        if not await DocumentChunkRepository().has_live_chunks(
            db_session, owner_id, document_ids=targets
        ):
            return SearchResults([], mode="keyword")

        semantic: list[tuple[float, DocumentChunk]] = []
        semantic_available = False
        # Only embed the question when stored vectors exist to compare with.
        if await ChunkEmbeddingRepository().has_vectors(
            db_session, owner_id, settings.embedding_model, document_ids=targets
        ):
            semantic, semantic_available = await _semantic_matches(
                owner_id, query, db_session, targets
            )
        if not keywords and not semantic:
            return SearchResults(
                [], mode="hybrid" if semantic_available else "keyword"
            )

        keyword = await _keyword_matches(owner_id, keywords, db_session, targets)
        if not semantic and not keyword:
            return SearchResults([], mode="hybrid" if semantic_available else "keyword")

        scores: dict[int, float] = {}
        chunks: dict[int, DocumentChunk] = {}
        semantic_rank: dict[int, int] = {}
        keyword_rank: dict[int, int] = {}
        strength: dict[int, float] = {}

        for rank, (score, chunk) in enumerate(semantic, start=1):
            semantic_rank[chunk.id] = rank
            scores[chunk.id] = scores.get(chunk.id, 0.0) + 1.0 / (RRF_K + rank)
            chunks.setdefault(chunk.id, chunk)
            strength[chunk.id] = round(float(score), 4)

        for rank, (hits, chunk) in enumerate(keyword, start=1):
            keyword_rank[chunk.id] = rank
            scores[chunk.id] = scores.get(chunk.id, 0.0) + 1.0 / (RRF_K + rank)
            chunks.setdefault(chunk.id, chunk)
            # Keyword hits keep a whole-number score, which the M5 API promised.
            strength[chunk.id] = max(strength.get(chunk.id, 0.0), float(hits))

        document_repository = DocumentRepository()
        names: dict[int, str] = {}
        for document_key in {chunk.document_id for chunk in chunks.values()}:
            document = await document_repository.get_by_id_and_owner(
                db_session, document_key, owner_id
            )
            names[document_key] = (
                document.display_name
                if document is not None
                else f"document {document_key}"
            )

        ordered = sorted(
            chunks.values(),
            key=lambda chunk: (
                -scores[chunk.id],
                chunk.document_id,
                chunk.chunk_index,
            ),
        )

        rows: list[dict] = []
        for chunk in ordered[: max(0, limit)]:
            in_semantic = chunk.id in semantic_rank
            in_keyword = chunk.id in keyword_rank
            if in_semantic and in_keyword:
                match_type = "both"
            elif in_semantic:
                match_type = "semantic"
            else:
                match_type = "keyword"

            rows.append(
                {
                    "chunk_id": chunk.id,
                    "document_id": chunk.document_id,
                    "document_name": names.get(chunk.document_id, ""),
                    "page_number": chunk.page_number,
                    "chunk_index": chunk.chunk_index,
                    "content": chunk.content,
                    "section_hint": chunk.section_hint,
                    "score": strength.get(chunk.id, 0.0),
                    "from_ocr": chunk.from_ocr,
                    "match_type": match_type,
                }
            )

        return SearchResults(
            rows, mode="hybrid" if semantic_available else "keyword"
        )
    except Exception as exc:  # noqa: BLE001 - retrieval is best effort
        logger.warning("Document retrieval failed: %s", type(exc).__name__)
        return SearchResults([], mode="keyword")


async def build_document_context(
    owner_id: int,
    query: str,
    db_session: AsyncSession,
    document_id: int | None = None,
    limit: int = DEFAULT_CONTEXT_LIMIT,
) -> str:
    """Prompt block of grounded excerpts, each labelled with its source page.

    Search is hybrid now, so an excerpt can be cited because it means the same
    thing as the question rather than sharing a word with it. The block keeps
    the same format the model already knows.
    """
    try:
        results = await search_documents(
            owner_id, query, db_session, document_id=document_id, limit=limit
        )
        if not results:
            return ""

        logger.debug(
            "Document context: excerpts=%s mode=%s", len(results), results.mode
        )
        return (
            "Relevant document excerpts:\n"
            "Use these excerpts only for facts they contain. When you use one, "
            "cite its document label and page. If they do not contain the answer, "
            "say so and do not invent document facts.\n"
            + "\n---\n".join(
                f"[{result['document_name']}, page {result['page_number']}]\n"
                f"{result['content']}"
                for result in results
            )
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Document context build failed: %s", type(exc).__name__)
        return ""
