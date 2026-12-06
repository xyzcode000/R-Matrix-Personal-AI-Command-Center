from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditEvent
from app.repositories.base import BaseRepository


class AuditEventRepository(BaseRepository[AuditEvent]):
    """Read/write access to audit events."""

    def __init__(self) -> None:
        super().__init__(AuditEvent)

    async def find_recent(
        self,
        session: AsyncSession,
        limit: int = 50,
    ) -> list[AuditEvent]:
        # created_at has second granularity in SQLite, so id breaks ties to keep
        # the order deterministic.
        statement = (
            select(AuditEvent)
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            .limit(limit)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())
