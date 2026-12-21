from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import NotFoundError, ServiceUnavailableError
from app.core.security import utcnow_naive
from app.models.chat import Conversation, Message
from app.repositories.auth import OwnerProfileRepository
from app.repositories.chat import ConversationRepository, MessageRepository
from app.services.ai.ollama_provider import OllamaProvider
from app.services.documents.retrieval import build_document_context
from app.services.memory.extractor import (
    MAX_EXTRACTION_MESSAGES as MEMORY_EXTRACTION_MESSAGE_LIMIT,
    extract_memory_candidates,
)
from app.services.memory.retrieval import build_memory_context

logger = logging.getLogger("r_matrix.ai.orchestrator")

settings = get_settings()

SYSTEM_PROMPT_TEMPLATE = (
    "You are R Matrix, a private personal AI assistant for {owner_name}. "
    "Be direct, accurate and honest. Today is {date} {time} {tz_label}."
)

CONTEXT_MESSAGE_LIMIT = 20

# Short greetings and thanks need no retrieval, no extra model call and no
# memory proposal. Longer or factual messages take the full path.
_SIMPLE_WORDS = frozenset(
    {
        "hi", "hello", "hey", "hiya", "yo", "thanks", "thank", "you", "thx",
        "ok", "okay", "sure", "great", "nice", "cool", "bye", "goodbye", "yes",
        "no", "yep", "nope", "morning", "afternoon", "evening", "night", "good",
        "how", "are", "doing", "whats", "up", "see", "later", "got", "it",
        "alright", "fine", "hows",
    }
)
_SIMPLE_PHRASES = frozenset(
    {
        "how are you", "how are you doing", "how is it going", "hows it going",
        "whats up", "thank you", "thanks a lot", "thank you so much",
        "good morning", "good afternoon", "good evening", "good night",
        "see you", "see you later", "got it",
    }
)
_PERSONAL_FACT_RE = re.compile(
    r"\b(i am|i'm|i live|i work|i study|i like|i love|i prefer|i use|i have|"
    r"i own|i want|i need|i plan|i usually|i always|i never|"
    r"remember(?: that| this)?|note that|my name|my favou?rite|my birthday|"
    r"my goal|my project|my job|my role)\b"
)


def is_lightweight_message(text: str) -> bool:
    """True for short greetings, thanks and acknowledgements."""
    cleaned = re.sub(r"[^a-z0-9'\s]", " ", (text or "").lower())
    cleaned = " ".join(cleaned.replace("'", "").split())
    if not cleaned or len(cleaned) > 80:
        return False
    if cleaned in _SIMPLE_PHRASES:
        return True
    words = cleaned.split()
    if len(words) > 6:
        return False
    return all(word in _SIMPLE_WORDS for word in words)


def should_extract_memory(text: str) -> bool:
    """Only propose memories from statements of personal fact, not questions."""
    stripped = (text or "").strip()
    if is_lightweight_message(stripped) or stripped.endswith("?"):
        return False
    return bool(_PERSONAL_FACT_RE.search(stripped.lower()))


# Strong references to best-effort background memory extraction tasks.
_MEMORY_EXTRACTION_TASKS: set[asyncio.Task] = set()


def _owner_timezone():
    """Owner timezone, falling back to a fixed offset when tzdata is absent."""
    try:
        return ZoneInfo(settings.owner_timezone)
    except Exception:  # noqa: BLE001 - Windows often ships without tzdata
        if settings.owner_timezone == "Asia/Kolkata":
            return timezone(timedelta(hours=5, minutes=30), "IST")
        return timezone.utc


class ChatOrchestrator:
    """Coordinates one chat turn: context, model call, persistence."""

    def __init__(self) -> None:
        self.provider = OllamaProvider()

    async def _system_prompt(self, db_session: AsyncSession) -> str:
        profile = await OwnerProfileRepository().get_first(db_session)
        owner_name = profile.display_name if profile is not None else "the owner"
        now = datetime.now(_owner_timezone())
        return SYSTEM_PROMPT_TEMPLATE.format(
            owner_name=owner_name,
            date=now.strftime("%Y-%m-%d"),
            time=now.strftime("%H:%M"),
            tz_label=now.strftime("%Z") or settings.owner_timezone,
        )

    async def chat(
        self,
        db_session: AsyncSession,
        owner_id: int,
        conversation_id: int | None,
        user_message: str,
        model: str | None = None,
        stream: bool = False,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> dict | AsyncGenerator[str, None]:
        conversations = ConversationRepository()
        messages = MessageRepository()

        if conversation_id is None:
            conversation = Conversation(
                owner_id=owner_id,
                title="New Conversation",
                model_name=model or self.provider.default_model,
                message_count=0,
            )
            await conversations.create(db_session, conversation)
            await db_session.commit()
        else:
            conversation = await conversations.get_by_id_and_owner(
                db_session, conversation_id, owner_id
            )
            if conversation is None:
                raise NotFoundError("Conversation not found.")

        await messages.create(
            db_session,
            Message(
                conversation_id=conversation.id,
                owner_id=owner_id,
                role="user",
                content=user_message,
            ),
        )
        await conversations.update_last_message(
            db_session, conversation, utcnow_naive()
        )
        await db_session.commit()

        model_name = model or conversation.model_name or self.provider.default_model

        history = await messages.get_recent_context(
            db_session, conversation.id, limit=CONTEXT_MESSAGE_LIMIT
        )

        system_prompt = await self._system_prompt(db_session)
        lightweight = is_lightweight_message(user_message)
        if not lightweight:
            # Only approved, unexpired memory reaches the model; the retrieval
            # service already filters for that and never raises.
            memory_context = await build_memory_context(
                owner_id, user_message, db_session
            )
            if memory_context:
                system_prompt = f"{system_prompt}\n\n{memory_context}"

            # Grounded excerpts from the owner's own documents, cited by page.
            doc_context = await build_document_context(
                owner_id, user_message, db_session
            )
            if doc_context:
                system_prompt = f"{system_prompt}\n\n{doc_context}"
            logger.debug("Document context injected=%s", bool(doc_context))

        ollama_messages: list[dict] = [
            {"role": "system", "content": system_prompt}
        ]
        for row in history:
            if row.role in ("user", "assistant"):
                ollama_messages.append({"role": row.role, "content": row.content})

        # A missing model and a busy Ollama are different answers: the first
        # needs a pull, the second only needs a retry.
        await self.provider.ensure_model_ready(model_name)

        if stream:
            return self._stream_turn(
                db_session,
                owner_id,
                conversation,
                ollama_messages,
                model_name,
                session_factory=session_factory,
                extract_memory=should_extract_memory(user_message),
            )

        result = await self.provider.generate(ollama_messages, model=model_name)
        if not str(result.get("content") or "").strip():
            raise ServiceUnavailableError(
                "The local model returned an empty response. Try again."
            )

        assistant = Message(
            conversation_id=conversation.id,
            owner_id=owner_id,
            role="assistant",
            content=result["content"],
            model_name=result["model"],
            tool_calls=(
                json.dumps(result["tool_calls"]) if result["tool_calls"] else None
            ),
            finish_reason=result["finish_reason"],
            prompt_tokens=result["prompt_tokens"],
            completion_tokens=result["completion_tokens"],
            latency_ms=result["latency_ms"],
        )
        await messages.create(db_session, assistant)
        await conversations.update_last_message(
            db_session, conversation, utcnow_naive()
        )
        if conversation.model_name is None:
            conversation.model_name = result["model"]
        await db_session.commit()

        if should_extract_memory(user_message):
            await self._extract_memory(db_session, conversation.id, owner_id)

        return {
            "conversation_id": conversation.id,
            "message_id": assistant.id,
            "content": result["content"],
            "model": result["model"],
            "finish_reason": result["finish_reason"],
            "tool_calls": result["tool_calls"],
            "latency_ms": result["latency_ms"],
        }

    def _schedule_memory_extraction(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        conversation_id: int,
        owner_id: int,
    ) -> None:
        """Start extraction after the reply without holding the stream open."""
        task = asyncio.create_task(
            self._extract_memory_in_background(
                session_factory, conversation_id, owner_id
            )
        )
        _MEMORY_EXTRACTION_TASKS.add(task)
        task.add_done_callback(_MEMORY_EXTRACTION_TASKS.discard)

    async def _extract_memory_in_background(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        conversation_id: int,
        owner_id: int,
    ) -> None:
        try:
            async with session_factory() as session:
                await self._extract_memory(session, conversation_id, owner_id)
        except asyncio.CancelledError:
            return
        except Exception as exc:  # noqa: BLE001 - best effort only
            logger.warning(
                "Background memory extraction failed: conversation=%s error=%s",
                conversation_id,
                type(exc).__name__,
            )

    async def _extract_memory(
        self,
        db_session: AsyncSession,
        conversation_id: int,
        owner_id: int,
    ) -> None:
        """Propose memory candidates for the turn that was just saved.

        Best effort by design: any failure is logged and swallowed so a chat
        turn can never fail because of memory extraction. Only ids and counts
        are logged, never message or memory text.
        """
        try:
            history = await MessageRepository().get_recent_context(
                db_session,
                conversation_id,
                limit=MEMORY_EXTRACTION_MESSAGE_LIMIT,
            )
            payload = [
                {"role": row.role, "content": row.content}
                for row in history
                if row.role in ("user", "assistant")
            ]
            created = await extract_memory_candidates(
                conversation_id, payload, owner_id, db_session
            )
        except Exception as exc:  # noqa: BLE001 - never break the turn
            logger.warning(
                "Memory extraction trigger failed: conversation=%s error=%s",
                conversation_id,
                type(exc).__name__,
            )
            return

        if created:
            logger.info(
                "Memory: %s candidate(s) extracted from conversation %s",
                len(created),
                conversation_id,
            )

    async def _stream_turn(
        self,
        db_session: AsyncSession,
        owner_id: int,
        conversation: Conversation,
        ollama_messages: list[dict],
        model_name: str,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        extract_memory: bool = True,
    ) -> AsyncGenerator[str, None]:
        """Relay model chunks, then persist the assembled assistant message."""
        messages = MessageRepository()
        conversations = ConversationRepository()

        chunks: list[str] = []
        error_text: str | None = None
        started = time.perf_counter()

        async for chunk in self.provider.stream(ollama_messages, model=model_name):
            if chunk == "[DONE]":
                break
            if chunk.startswith("[ERROR:"):
                error_text = chunk
                yield chunk
                break
            chunks.append(chunk)
            yield chunk

        if error_text is None and not chunks:
            error_text = "[ERROR: The local model returned an empty response. Try again.]"
            yield error_text

        latency_ms = int((time.perf_counter() - started) * 1000)
        content = error_text if error_text is not None else "".join(chunks)

        assistant = Message(
            conversation_id=conversation.id,
            owner_id=owner_id,
            role="assistant",
            content=content,
            model_name=model_name,
            finish_reason="error" if error_text is not None else "stop",
            latency_ms=latency_ms,
        )
        await messages.create(db_session, assistant)
        await conversations.update_last_message(
            db_session, conversation, utcnow_naive()
        )
        await db_session.commit()

        if error_text is not None:
            return

        yield "[DONE]"

        # Runs after the final sentinel in the background: the owner already
        # has the answer, so extraction must not hold the stream open.
        if extract_memory and session_factory is not None:
            self._schedule_memory_extraction(
                session_factory, conversation.id, owner_id
            )
