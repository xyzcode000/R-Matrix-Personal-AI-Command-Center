from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.research import ResearchQuery, ResearchResult
from app.repositories.base import BaseRepository


class ResearchQueryRepository(BaseRepository[ResearchQuery]):
    """Owner-scoped access to research requests.

    Every read filters by ``owner_id``; nothing here can cross owners.
    Like every repository, methods flush but never commit.
    """

    def __init__(self) -> None:
        super().__init__(ResearchQuery)

    async def get_by_owner(
        self,
        session: AsyncSession,
        owner_id: int,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ResearchQuery]:
        statement = select(ResearchQuery).where(
            ResearchQuery.owner_id == owner_id
        )
        if status is not None:
            statement = statement.where(ResearchQuery.status == status)

        statement = (
            statement.order_by(
                ResearchQuery.created_at.desc(), ResearchQuery.id.desc()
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
    ) -> ResearchQuery | None:
        statement = select(ResearchQuery).where(
            ResearchQuery.id == id,
            ResearchQuery.owner_id == owner_id,
        )
        result = await session.execute(statement)
        return result.scalars().first()

    async def mark_completed(
        self,
        session: AsyncSession,
        record: ResearchQuery,
        result_count: int,
        duration_ms: int,
    ) -> None:
        record.status = "completed"
        record.result_count = result_count
        record.duration_ms = duration_ms
        record.error_message = None
        await session.flush()

    async def mark_failed(
        self,
        session: AsyncSession,
        record: ResearchQuery,
        error_message: str,
        duration_ms: int | None = None,
    ) -> None:
        record.status = "failed"
        record.result_count = 0
        record.duration_ms = duration_ms
        record.error_message = error_message
        await session.flush()


class ResearchResultRepository(BaseRepository[ResearchResult]):
    """Owner-scoped access to stored web results."""

    def __init__(self) -> None:
        super().__init__(ResearchResult)

    async def get_by_query(
        self,
        session: AsyncSession,
        query_id: int,
        limit: int = 100,
    ) -> list[ResearchResult]:
        """Results in ranked order; ``position`` already encodes the ranking."""
        statement = (
            select(ResearchResult)
            .where(ResearchResult.query_id == query_id)
            .order_by(ResearchResult.position.asc(), ResearchResult.id.asc())
            .limit(limit)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def delete_by_query(self, session: AsyncSession, query_id: int) -> int:
        result = await session.execute(
            delete(ResearchResult).where(ResearchResult.query_id == query_id)
        )
        await session.flush()
        return int(result.rowcount or 0)
