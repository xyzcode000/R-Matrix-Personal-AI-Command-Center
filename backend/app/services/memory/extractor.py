from __future__ import annotations

import json
import logging
import re
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import utcnow_naive
from app.models.memory import MEMORY_CATEGORIES, MemoryItem
from app.repositories.memory import MemoryRepository
from app.services.ai.ollama_provider import OllamaProvider

logger = logging.getLogger("r_matrix.memory.extractor")

settings = get_settings()

EXTRACTION_PROMPT = """\
You are a memory extraction assistant. Given a conversation exchange,
identify facts worth remembering long-term about the user.
Extract only clearly stated facts — do not infer or guess.
Return a JSON array of objects, each with:
  "content": "the memory text, written as a clear fact",
  "category": "profile|project|preference|fact|temporary",
  "confidence": 0.1 to 1.0,
  "expires_in_days": null or integer (for temporary items only)
Return an empty array [] if nothing is worth remembering.
Return only valid JSON, no explanation, no markdown.

Conversation:
{conversation_text}
"""

# Used when the source is a document rather than a conversation (M9.5).
DOCUMENT_EXTRACTION_PROMPT = """\
You are a memory extraction assistant. Given the text of one document,
identify facts worth remembering long-term about the user.
Extract only facts clearly stated in the text — do not infer or guess.
Return a JSON array of objects, each with:
  "content": "the memory text, written as a clear fact",
  "category": "profile|project|preference|fact|temporary",
  "confidence": 0.1 to 1.0,
  "expires_in_days": null or integer (for temporary items only)
Return an empty array [] if nothing is worth remembering.
Return only valid JSON, no explanation, no markdown.

Document text:
{conversation_text}
"""

# Only the tail of a conversation is worth re-reading on every turn.
MAX_EXTRACTION_MESSAGES = 10
MIN_CONTENT_LENGTH = 10
# Above this token-overlap ratio a candidate is treated as a duplicate.
NEAR_DUPLICATE_RATIO = 0.8
TEMPORARY_DEFAULT_DAYS = 7
MAX_EXTRACTION_TOKENS = 512
EXTRACTION_TEMPERATURE = 0.1

_WORD_RE = re.compile(r"[a-z0-9]+")


def _format_conversation(messages: list[dict]) -> str:
    lines = []
    for message in messages:
        role = str(message.get("role") or "user").upper()
        content = str(message.get("content") or "")
        lines.append(f"{role}: {content}")
    return "\n".join(lines)


def _parse_json_array(raw: str) -> list:
    """Parse the model's reply, tolerating a stray code fence.

    Anything that is not a JSON array raises ValueError so the caller can log
    a single warning and give up on this turn.
    """
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1] if "\n" in text else ""
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end == -1 or end < start:
        raise ValueError("no JSON array in model output")
    payload = json.loads(text[start : end + 1])
    if not isinstance(payload, list):
        raise ValueError("model output is not a JSON array")
    return payload


def _tokens(text: str) -> set[str]:
    return set(_WORD_RE.findall((text or "").lower()))


def _similarity(candidate: str, existing: str) -> float:
    """Token overlap normalised by the longer text; 1.0 means identical words."""
    left, right = _tokens(candidate), _tokens(existing)
    if not left or not right:
        return 0.0
    return len(left & right) / max(len(left), len(right))


def _coerce_confidence(value: object) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.5
    return min(1.0, max(0.0, number))


def _expiry_for(category: str, value: object) -> object:
    if category != "temporary":
        return None
    try:
        days = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        days = TEMPORARY_DEFAULT_DAYS
    return utcnow_naive() + timedelta(days=max(1, days))


async def _is_near_duplicate(
    repository: MemoryRepository,
    session: AsyncSession,
    owner_id: int,
    content: str,
) -> bool:
    """Compare against approved memory using the first eight words."""
    probe = " ".join(content.split()[:8])
    if not probe:
        return False
    existing = await repository.search_approved(session, owner_id, probe, limit=10)
    return any(
        _similarity(content, item.content) > NEAR_DUPLICATE_RATIO for item in existing
    )


async def extract_memory_candidates(
    conversation_id: int,
    messages: list[dict],
    owner_id: int,
    db_session: AsyncSession,
    *,
    source_type: str = "conversation",
    prompt_template: str | None = None,
) -> list[MemoryItem]:
    """Propose memory items from a conversation turn or a document.

    ``source_type`` and ``source_id`` are recorded on every item, so the owner
    can see where a proposed memory came from. Everything is pending until the
    owner approves it.

    Everything here is best effort: an unreachable model, unparsable output or
    an unexpected storage error logs a warning and returns [] so a chat turn
    can never fail because of memory extraction. Content and message text are
    never logged — only ids and counts.
    """
    window = list(messages or [])[-MAX_EXTRACTION_MESSAGES:]
    if not window:
        return []

    try:
        prompt = (prompt_template or EXTRACTION_PROMPT).format(
            conversation_text=_format_conversation(window)
        )
        try:
            result = await OllamaProvider().generate(
                [{"role": "user", "content": prompt}],
                model=settings.ollama_model,
                temperature=EXTRACTION_TEMPERATURE,
                max_tokens=MAX_EXTRACTION_TOKENS,
            )
        except Exception as exc:  # noqa: BLE001 - extraction must never raise
            logger.warning(
                "Memory extraction skipped: model unavailable "
                "conversation=%s error=%s",
                conversation_id,
                type(exc).__name__,
            )
            return []

        try:
            candidates = _parse_json_array(str(result.get("content") or ""))
        except (ValueError, TypeError):
            logger.warning(
                "Memory extraction skipped: unparsable model output "
                "conversation=%s",
                conversation_id,
            )
            return []

        repository = MemoryRepository()
        created: list[MemoryItem] = []
        skipped = 0

        for entry in candidates:
            if not isinstance(entry, dict):
                skipped += 1
                continue

            content = str(entry.get("content") or "").strip()
            category = str(entry.get("category") or "").strip().lower()
            if len(content) < MIN_CONTENT_LENGTH or category not in MEMORY_CATEGORIES:
                skipped += 1
                continue

            if await _is_near_duplicate(repository, db_session, owner_id, content):
                skipped += 1
                continue

            item = MemoryItem(
                owner_id=owner_id,
                content=content,
                category=category,
                source_type=source_type,
                source_id=conversation_id,
                source_detail=(
                    f"messages {len(window)}"
                    if source_type == "conversation"
                    else "document text"
                ),
                confidence=_coerce_confidence(entry.get("confidence")),
                approval_state="pending",
                expires_at=_expiry_for(category, entry.get("expires_in_days")),
            )
            await repository.create(db_session, item)
            await db_session.commit()
            created.append(item)

        logger.info(
            "Memory extraction: source_type=%s source_id=%s found=%s skipped=%s",
            source_type,
            conversation_id,
            len(created),
            skipped,
        )
        return created

    except Exception as exc:  # noqa: BLE001 - never break the chat turn
        logger.warning(
            "Memory extraction failed: conversation=%s error=%s",
            conversation_id,
            type(exc).__name__,
        )
        try:
            await db_session.rollback()
        except Exception:  # noqa: BLE001
            pass
        return []
