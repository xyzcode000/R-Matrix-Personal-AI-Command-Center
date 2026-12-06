from __future__ import annotations

from typing import Generic, TypeVar

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import Base

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    """Generic async CRUD repository.

    Every method takes the ``AsyncSession`` first and never commits: the caller
    owns the transaction boundary.
    """

    def __init__(self, model: type[ModelT]) -> None:
        self.model = model

    async def get_by_id(self, session: AsyncSession, id: int) -> ModelT | None:
        return await session.get(self.model, id)

    async def get_all(
        self,
        session: AsyncSession,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ModelT]:
        statement = (
            select(self.model)
            .order_by(self.model.id.asc())
            .limit(limit)
            .offset(offset)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def create(self, session: AsyncSession, obj: ModelT) -> ModelT:
        session.add(obj)
        # Flush (not commit) so server defaults and the primary key are populated.
        await session.flush()
        await session.refresh(obj)
        return obj

    async def delete(self, session: AsyncSession, obj: ModelT) -> None:
        await session.delete(obj)
        await session.flush()

    async def count(self, session: AsyncSession) -> int:
        statement = select(func.count()).select_from(self.model)
        result = await session.execute(statement)
        return int(result.scalar_one())
