from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import utcnow_naive
from app.models.memory import MemoryItem
from app.repositories.base import BaseRepository


class MemoryRepository(BaseRepository[MemoryItem]):
    """Owner-scoped access to memory items.

    Every read filters by ``owner_id``; nothing here can cross owners.
    Like every repository, methods flush but never commit.
    """

    def __init__(self) -> None:
        super().__init__(MemoryItem)

    async def get_by_owner(
        self,
        session: AsyncSession,
        owner_id: int,
        category: str | None = None,
        approval_state: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[MemoryItem]:
        statement = select(MemoryItem).where(MemoryItem.owner_id == owner_id)
        if category is not None:
            statement = statement.where(MemoryItem.category == category)
        if approval_state is not None:
            statement = statement.where(MemoryItem.approval_state == approval_state)

        statement = (
            statement.order_by(MemoryItem.created_at.desc(), MemoryItem.id.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def get_pending(
        self,
        session: AsyncSession,
        owner_id: int,
    ) -> list[MemoryItem]:
        """Every pending item, oldest first so review runs in arrival order."""
        statement = (
            select(MemoryItem)
            .where(
                MemoryItem.owner_id == owner_id,
                MemoryItem.approval_state == "pending",
            )
            .order_by(MemoryItem.created_at.asc(), MemoryItem.id.asc())
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def get_approved(
        self,
        session: AsyncSession,
        owner_id: int,
        category: str | None = None,
        limit: int = 50,
    ) -> list[MemoryItem]:
        """Approved, unexpired items. This is the only prompt-eligible set."""
        now = utcnow_naive()
        statement = select(MemoryItem).where(
            MemoryItem.owner_id == owner_id,
            MemoryItem.approval_state == "approved",
            or_(MemoryItem.expires_at.is_(None), MemoryItem.expires_at > now),
        )
        if category is not None:
            statement = statement.where(MemoryItem.category == category)

        statement = statement.order_by(
            MemoryItem.created_at.desc(), MemoryItem.id.desc()
        ).limit(limit)
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def count_approved_by_sources(
        self,
        session: AsyncSession,
        owner_id: int,
        source_type: str,
        source_ids: list[int],
    ) -> int:
        """Approved items that still point at one of these sources."""
        if not source_ids:
            return 0
        statement = select(func.count(MemoryItem.id)).where(
            MemoryItem.owner_id == owner_id,
            MemoryItem.source_type == source_type,
            MemoryItem.source_id.in_(source_ids),
            MemoryItem.approval_state == "approved",
        )
        result = await session.execute(statement)
        return int(result.scalar_one() or 0)

    async def approve(self, session: AsyncSession, item: MemoryItem) -> None:
        item.approval_state = "approved"
        item.approved_at = utcnow_naive()
        await session.flush()

    async def reject(self, session: AsyncSession, item: MemoryItem) -> None:
        """Reject without deleting: the row stays as an audit trail."""
        item.approval_state = "rejected"
        item.approved_at = None
        await session.flush()

    async def search_approved(
        self,
        session: AsyncSession,
        owner_id: int,
        query: str,
        limit: int = 10,
    ) -> list[MemoryItem]:
        """Case-insensitive substring search across approved, unexpired items.

        SQLite's LIKE is already case-insensitive for ASCII, but compare both
        sides through LOWER() so the behaviour does not depend on the dialect.
        """
        term = (query or "").strip()
        if not term:
            return []

        now = utcnow_naive()
        statement = (
            select(MemoryItem)
            .where(
                MemoryItem.owner_id == owner_id,
                MemoryItem.approval_state == "approved",
                or_(MemoryItem.expires_at.is_(None), MemoryItem.expires_at > now),
                func.lower(MemoryItem.content).like(f"%{term.lower()}%"),
            )
            .order_by(MemoryItem.confidence.desc(), MemoryItem.created_at.desc())
            .limit(limit)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def get_by_id_and_owner(
        self,
        session: AsyncSession,
        id: int,  # noqa: A002 - mirrors the API parameter name
        owner_id: int,
    ) -> MemoryItem | None:
        statement = select(MemoryItem).where(
            MemoryItem.id == id,
            MemoryItem.owner_id == owner_id,
        )
        result = await session.execute(statement)
        return result.scalars().first()
