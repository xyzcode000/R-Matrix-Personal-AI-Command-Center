from __future__ import annotations

import json
import logging
from collections.abc import AsyncGenerator

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.v1.deps import require_auth
from app.core.errors import NotFoundError, RMatrixError
from app.db import get_db, get_session_factory
from app.models.auth import Session
from app.models.chat import Conversation, Message
from app.repositories.chat import ConversationRepository, MessageRepository
from app.services.ai.orchestrator import ChatOrchestrator

logger = logging.getLogger("r_matrix.api.chat")

conversation_router = APIRouter(prefix="/api/v1/conversations", tags=["chat"])
quick_router = APIRouter(prefix="/api/v1/chat", tags=["chat"])

DEFAULT_TITLE = "New Conversation"


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=100)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=32_000)
    model: str | None = Field(default=None, max_length=100)
    stream: bool = False


class QuickChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=32_000)
    model: str | None = Field(default=None, max_length=100)


def _iso(value) -> str | None:
    return f"{value.isoformat()}Z" if value is not None else None


def _conversation_payload(conversation: Conversation) -> dict:
    return {
        "id": conversation.id,
        "title": conversation.title,
        "created_at": _iso(conversation.created_at),
        "model_name": conversation.model_name,
        "message_count": conversation.message_count,
        "last_message_at": _iso(conversation.last_message_at),
        "archived_at": _iso(conversation.archived_at),
    }


def _message_payload(message: Message) -> dict:
    return {
        "id": message.id,
        "role": message.role,
        "content": message.content,
        "model_name": message.model_name,
        "finish_reason": message.finish_reason,
        "tool_calls": json.loads(message.tool_calls) if message.tool_calls else None,
        "prompt_tokens": message.prompt_tokens,
        "completion_tokens": message.completion_tokens,
        "latency_ms": message.latency_ms,
        "created_at": _iso(message.created_at),
    }


@conversation_router.post("")
async def create_conversation(
    payload: ConversationCreate,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    conversation = Conversation(
        owner_id=auth.owner_id,
        title=payload.title or DEFAULT_TITLE,
        model_name=payload.model,
    )
    await ConversationRepository().create(db, conversation)
    await db.commit()
    return {
        "id": conversation.id,
        "title": conversation.title,
        "created_at": _iso(conversation.created_at),
        "model_name": conversation.model_name,
    }


@conversation_router.get("")
async def list_conversations(
    include_archived: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    rows = await ConversationRepository().get_by_owner(
        db,
        auth.owner_id,
        include_archived=include_archived,
        limit=limit,
        offset=offset,
    )
    return [_conversation_payload(row) for row in rows]


@conversation_router.get("/{conversation_id}")
async def get_conversation(
    conversation_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    conversation = await ConversationRepository().get_by_id_and_owner(
        db, conversation_id, auth.owner_id
    )
    if conversation is None:
        raise NotFoundError("Conversation not found.")
    return _conversation_payload(conversation)


@conversation_router.delete("/{conversation_id}")
async def archive_conversation(
    conversation_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    repository = ConversationRepository()
    conversation = await repository.get_by_id_and_owner(
        db, conversation_id, auth.owner_id
    )
    if conversation is None:
        raise NotFoundError("Conversation not found.")

    await repository.archive(db, conversation)
    await db.commit()
    return {"archived": True}


@conversation_router.get("/{conversation_id}/messages")
async def list_messages(
    conversation_id: int,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    conversation = await ConversationRepository().get_by_id_and_owner(
        db, conversation_id, auth.owner_id
    )
    if conversation is None:
        raise NotFoundError("Conversation not found.")

    rows = await MessageRepository().get_by_conversation(
        db, conversation_id, limit=limit, offset=offset
    )
    return [_message_payload(row) for row in rows]


async def _stream_chat(
    factory: async_sessionmaker[AsyncSession],
    owner_id: int,
    conversation_id: int,
    message: str,
    model: str | None,
) -> AsyncGenerator[str, None]:
    """SSE body for a streaming turn.

    Opens its own session: FastAPI closes yield dependencies (get_db) before a
    streaming body is consumed, so the request-scoped session cannot be used
    here. The factory arrives as a dependency so tests can override it.
    """
    async with factory() as session:
        try:
            source = await ChatOrchestrator().chat(
                session,
                owner_id,
                conversation_id,
                message,
                model=model,
                stream=True,
            )
        except RMatrixError as exc:
            yield f"data: [ERROR: {exc.message}]\n\n"
            return

        try:
            async for chunk in source:
                for line in chunk.splitlines() or [""]:
                    yield f"data: {line}\n\n"
        except RMatrixError as exc:
            yield f"data: [ERROR: {exc.message}]\n\n"


@conversation_router.post("/{conversation_id}/chat")
async def chat_in_conversation(
    conversation_id: int,
    payload: ChatRequest,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
    factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
):
    if payload.stream:
        # Check ownership before streaming so a bad id still gets a JSON 404.
        conversation = await ConversationRepository().get_by_id_and_owner(
            db, conversation_id, auth.owner_id
        )
        if conversation is None:
            raise NotFoundError("Conversation not found.")

        return StreamingResponse(
            _stream_chat(
                factory,
                auth.owner_id,
                conversation_id,
                payload.message,
                payload.model,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    return await ChatOrchestrator().chat(
        db,
        auth.owner_id,
        conversation_id,
        payload.message,
        model=payload.model,
        stream=False,
    )


@quick_router.post("/quick")
async def quick_chat(
    payload: QuickChatRequest,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await ChatOrchestrator().chat(
        db,
        auth.owner_id,
        None,
        payload.message,
        model=payload.model,
        stream=False,
    )
