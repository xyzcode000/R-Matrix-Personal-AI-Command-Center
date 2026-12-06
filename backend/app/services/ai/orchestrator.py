from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import NotFoundError, ServiceUnavailableError
from app.core.security import utcnow_naive
from app.models.chat import Conversation, Message
from app.repositories.auth import OwnerProfileRepository
from app.repositories.chat import ConversationRepository, MessageRepository
from app.services.ai.ollama_provider import OllamaProvider

logger = logging.getLogger("r_matrix.ai.orchestrator")

settings = get_settings()

SYSTEM_PROMPT_TEMPLATE = (
    "You are R Matrix, a private personal AI assistant for {owner_name}. "
    "Be direct, accurate and honest. Today is {date} {time} {tz_label}."
)

CONTEXT_MESSAGE_LIMIT = 20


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
        ollama_messages: list[dict] = [
            {"role": "system", "content": await self._system_prompt(db_session)}
        ]
        for row in history:
            if row.role in ("user", "assistant"):
                ollama_messages.append({"role": row.role, "content": row.content})

        if not await self.provider.check_model_available(model_name):
            raise ServiceUnavailableError(
                f"Model '{model_name}' is not available in Ollama."
            )

        if stream:
            return self._stream_turn(
                db_session,
                owner_id,
                conversation,
                ollama_messages,
                model_name,
            )

        result = await self.provider.generate(ollama_messages, model=model_name)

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

        return {
            "conversation_id": conversation.id,
            "message_id": assistant.id,
            "content": result["content"],
            "model": result["model"],
            "finish_reason": result["finish_reason"],
            "tool_calls": result["tool_calls"],
            "latency_ms": result["latency_ms"],
        }

    async def _stream_turn(
        self,
        db_session: AsyncSession,
        owner_id: int,
        conversation: Conversation,
        ollama_messages: list[dict],
        model_name: str,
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
