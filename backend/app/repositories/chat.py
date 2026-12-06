from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import utcnow_naive
from app.models.chat import Conversation, Message
from app.repositories.base import BaseRepository


class ConversationRepository(BaseRepository[Conversation]):
    """Access to chat conversations."""

    def __init__(self) -> None:
        super().__init__(Conversation)

    async def get_by_owner(
        self,
        session: AsyncSession,
        owner_id: int,
        include_archived: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Conversation]:
        statement = select(Conversation).where(Conversation.owner_id == owner_id)
        if not include_archived:
            statement = statement.where(Conversation.archived_at.is_(None))

        # Most recently active first; conversations with no messages fall back
        # to creation time and sort last.
        statement = (
            statement.order_by(
                Conversation.last_message_at.desc().nullslast(),
                Conversation.created_at.desc(),
                Conversation.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def get_by_id_and_owner(
        self,
        session: AsyncSession,
        id: int,  # noqa: A002 - mirrors the API parameter name
        owner_id: int,
    ) -> Conversation | None:
        statement = select(Conversation).where(
            Conversation.id == id,
            Conversation.owner_id == owner_id,
        )
        result = await session.execute(statement)
        return result.scalars().first()

    async def archive(self, session: AsyncSession, conv: Conversation) -> None:
        conv.archived_at = utcnow_naive()
        await session.flush()

    async def update_last_message(
        self,
        session: AsyncSession,
        conv: Conversation,
        last_message_at: datetime,
    ) -> None:
        conv.message_count = (conv.message_count or 0) + 1
        conv.last_message_at = last_message_at
        await session.flush()


class MessageRepository(BaseRepository[Message]):
    """Access to conversation messages."""

    def __init__(self) -> None:
        super().__init__(Message)

    async def get_by_conversation(
        self,
        session: AsyncSession,
        conversation_id: int,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Message]:
        statement = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.id.asc())
            .limit(limit)
            .offset(offset)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def get_recent_context(
        self,
        session: AsyncSession,
        conversation_id: int,
        limit: int = 20,
    ) -> list[Message]:
        """The last ``limit`` messages, returned in chronological order."""
        statement = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.id.desc())
            .limit(limit)
        )
        result = await session.execute(statement)
        messages = list(result.scalars().all())
        messages.reverse()
        return messages
