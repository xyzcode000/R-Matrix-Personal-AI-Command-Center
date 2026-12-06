from __future__ import annotations

import logging
import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.memory import MemoryItem
from app.repositories.memory import MemoryRepository

logger = logging.getLogger("r_matrix.memory.retrieval")

KEYWORD_MIN_LENGTH = 4
PER_KEYWORD_LIMIT = 10
DEFAULT_RESULT_LIMIT = 5

_WORD_RE = re.compile(r"[a-z0-9]+")


def _keywords(query: str) -> list[str]:
    """Distinct lowercase words longer than three characters, in order."""
    seen: list[str] = []
    for word in _WORD_RE.findall((query or "").lower()):
        if len(word) >= KEYWORD_MIN_LENGTH and word not in seen:
            seen.append(word)
    return seen


def _score(item: MemoryItem, keywords: list[str]) -> int:
    content = (item.content or "").lower()
    return sum(1 for keyword in keywords if keyword in content)


async def get_relevant_memory(
    owner_id: int,
    query: str,
    db_session: AsyncSession,
    limit: int = DEFAULT_RESULT_LIMIT,
) -> list[dict]:
    """Approved memories that match a query, best first.

    Text search only: vector similarity is a later milestone. Never raises —
    a retrieval problem must not break the chat turn that asked for context.
    """
    try:
        keywords = _keywords(query)
        if not keywords:
            return []

        repository = MemoryRepository()
        found: dict[int, MemoryItem] = {}
        for keyword in keywords:
            rows = await repository.search_approved(
                db_session, owner_id, keyword, limit=PER_KEYWORD_LIMIT
            )
            for item in rows:
                found.setdefault(item.id, item)

        if not found:
            return []

        ranked = sorted(
            found.values(),
            key=lambda item: (-_score(item, keywords), -(item.confidence or 0.0)),
        )
        return [
            {
                "id": item.id,
                "content": item.content,
                "category": item.category,
                "confidence": item.confidence,
                "source_type": item.source_type,
            }
            for item in ranked[: max(0, limit)]
        ]
    except Exception as exc:  # noqa: BLE001 - retrieval is best effort
        logger.warning("Memory retrieval failed: %s", type(exc).__name__)
        return []


async def build_memory_context(
    owner_id: int,
    query: str,
    db_session: AsyncSession,
) -> str:
    """Prompt block describing approved memory relevant to a query."""
    try:
        results = await get_relevant_memory(
            owner_id, query, db_session, limit=DEFAULT_RESULT_LIMIT
        )
        if not results:
            return ""
        lines = "\n".join(
            f"- [{item['category']}] {item['content']}" for item in results
        )
        return f"Relevant context from memory:\n{lines}"
    except Exception as exc:  # noqa: BLE001
        logger.warning("Memory context build failed: %s", type(exc).__name__)
        return ""
