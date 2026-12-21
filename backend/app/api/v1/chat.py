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
from app.models.audit import AuditEvent
from app.models.auth import Session
from app.models.chat import Conversation, Message
from app.repositories.audit import AuditEventRepository
from app.repositories.chat import ConversationRepository, MessageRepository
from app.repositories.memory import MemoryRepository
from app.services.ai.orchestrator import ChatOrchestrator

logger = logging.getLogger("r_matrix.api.chat")

conversation_router = APIRouter(prefix="/api/v1/conversations", tags=["chat"])
quick_router = APIRouter(prefix="/api/v1/chat", tags=["chat"])

DEFAULT_TITLE = "New Conversation"
# One bulk request is bounded so a single call cannot hold the database long.
MAX_BULK_DELETE = 100


class BulkDeleteRequest(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=MAX_BULK_DELETE)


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


async def _audit(db: AsyncSession, owner_id: int, action: str, detail: str) -> None:
    """One audit row in its own transaction; ids and counts only."""
    try:
        await AuditEventRepository().create(
            db,
            AuditEvent(
                actor=f"owner:{owner_id}",
                action=action,
                resource="conversations",
                outcome="success",
                detail=detail[:500],
            ),
        )
        await db.commit()
    except Exception:  # noqa: BLE001 - audit must never undo the work
        await db.rollback()
        logger.warning("Audit event could not be written: action=%s", action)


async def _delete_conversations_permanently(
    db: AsyncSession, owner_id: int, ids: list[int]
) -> None:
    """Remove messages first, then the conversations. Not reversible."""
    await MessageRepository().delete_by_conversations(db, ids)
    await ConversationRepository().delete_many(db, owner_id, ids)
    await db.commit()


@conversation_router.post("/bulk-delete")
async def bulk_delete_conversations(
    payload: BulkDeleteRequest,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Permanently delete up to 100 owned conversations and their messages.

    Memory items are never deleted: approved items that pointed at a deleted
    conversation are counted and reported, so the owner can review them.
    """
    ids = list(dict.fromkeys(payload.ids))
    rows = await ConversationRepository().get_many_by_ids(db, auth.owner_id, ids)
    found = {row.id for row in rows}

    deleted: list[int] = []
    failed: list[int] = []
    for conversation in rows:
        try:
            await _delete_conversations_permanently(
                db, auth.owner_id, [conversation.id]
            )
            deleted.append(conversation.id)
        except Exception as exc:  # noqa: BLE001 - keep going through the batch
            await db.rollback()
            failed.append(conversation.id)
            logger.warning(
                "Bulk delete failed for conversation: id=%s error=%s",
                conversation.id,
                type(exc).__name__,
            )

    not_found = [identifier for identifier in ids if identifier not in found]
    memory_kept = await MemoryRepository().count_approved_by_sources(
        db, auth.owner_id, "conversation", deleted
    )

    await _audit(
        db,
        auth.owner_id,
        "conversations_bulk_deleted",
        (
            f"count={len(deleted)} failed={len(failed)} "
            f"ids={','.join(str(value) for value in deleted)}"
        ),
    )
    logger.info(
        "Conversations permanently deleted: owner=%s count=%s failed=%s",
        auth.owner_id,
        len(deleted),
        len(failed),
    )

    return {
        "deleted": deleted,
        "not_found": not_found,
        "failed": failed,
        "memory_items_kept": memory_kept,
    }


@conversation_router.delete("/{conversation_id}")
async def delete_conversation(
    conversation_id: int,
    permanent: bool = Query(default=False),
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Archive by default; delete for good with ``?permanent=true``."""
    repository = ConversationRepository()
    conversation = await repository.get_by_id_and_owner(
        db, conversation_id, auth.owner_id
    )
    if conversation is None:
        raise NotFoundError("Conversation not found.")

    if not permanent:
        await repository.archive(db, conversation)
        await db.commit()
        return {"archived": True}

    await _delete_conversations_permanently(db, auth.owner_id, [conversation_id])
    memory_kept = await MemoryRepository().count_approved_by_sources(
        db, auth.owner_id, "conversation", [conversation_id]
    )
    await _audit(
        db,
        auth.owner_id,
        "conversation_deleted",
        f"count=1 ids={conversation_id}",
    )
    logger.info(
        "Conversation permanently deleted: owner=%s id=%s",
        auth.owner_id,
        conversation_id,
    )
    return {"deleted": True, "permanent": True, "memory_items_kept": memory_kept}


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
                session_factory=factory,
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
                # no-transform stops the Next.js proxy from gzip-buffering the SSE body.
                "Cache-Control": "no-cache, no-transform",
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
