from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agents import AgentRun, TelegramCommand
from app.repositories.base import BaseRepository


class AgentRunRepository(BaseRepository[AgentRun]):
    """Owner-scoped access to agent runs.

    Every read filters by ``owner_id``; nothing here can cross owners.
    Like every repository, methods flush but never commit.
    """

    def __init__(self) -> None:
        super().__init__(AgentRun)

    async def get_by_owner(
        self,
        session: AsyncSession,
        owner_id: int,
        agent_name: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[AgentRun]:
        statement = select(AgentRun).where(AgentRun.owner_id == owner_id)
        if agent_name is not None:
            statement = statement.where(AgentRun.agent_name == agent_name)
        if status is not None:
            statement = statement.where(AgentRun.status == status)

        statement = (
            statement.order_by(AgentRun.created_at.desc(), AgentRun.id.desc())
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
    ) -> AgentRun | None:
        statement = select(AgentRun).where(
            AgentRun.id == id,
            AgentRun.owner_id == owner_id,
        )
        result = await session.execute(statement)
        return result.scalars().first()


class TelegramCommandRepository(BaseRepository[TelegramCommand]):
    """Append-only record of remote command attempts."""

    def __init__(self) -> None:
        super().__init__(TelegramCommand)

    async def get_by_chat(
        self,
        session: AsyncSession,
        telegram_chat_id: str,
        limit: int = 20,
    ) -> list[TelegramCommand]:
        statement = (
            select(TelegramCommand)
            .where(TelegramCommand.telegram_chat_id == telegram_chat_id)
            .order_by(
                TelegramCommand.created_at.desc(), TelegramCommand.id.desc()
            )
            .limit(limit)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())
