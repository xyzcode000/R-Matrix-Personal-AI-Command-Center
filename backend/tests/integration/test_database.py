from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.models import AuditEvent, Base
from app.repositories import AuditEventRepository


def _engine_for(path) -> AsyncEngine:
    return create_async_engine(
        f"sqlite+aiosqlite:///{path.as_posix()}",
        connect_args={"check_same_thread": False},
    )


@pytest.fixture
async def engine(tmp_path) -> AsyncIterator[AsyncEngine]:
    """A real SQLite file database with the schema created."""
    test_engine = _engine_for(tmp_path / "r_matrix_test.db")
    async with test_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    try:
        yield test_engine
    finally:
        await test_engine.dispose()


def _factory(engine: AsyncEngine) -> async_sessionmaker:
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


async def test_engine_uses_async_sqlite_driver(tmp_path) -> None:
    test_engine = _engine_for(tmp_path / "driver_check.db")
    try:
        assert test_engine.url.drivername == "sqlite+aiosqlite"
        async with test_engine.connect() as connection:
            assert connection.dialect.name == "sqlite"
    finally:
        await test_engine.dispose()


async def test_audit_events_table_and_indexes_exist(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        tables = await connection.run_sync(lambda sync: inspect(sync).get_table_names())
        columns = await connection.run_sync(
            lambda sync: [
                column["name"] for column in inspect(sync).get_columns("audit_events")
            ]
        )
        indexes = await connection.run_sync(
            lambda sync: [
                index["name"] for index in inspect(sync).get_indexes("audit_events")
            ]
        )

    assert "audit_events" in tables
    assert set(columns) == {
        "id",
        "created_at",
        "updated_at",
        "actor",
        "action",
        "resource",
        "outcome",
        "correlation_id",
        "detail",
    }
    assert len(columns) == 9
    assert "ix_audit_events_actor_action" in indexes
    assert "ix_audit_events_created_at" in indexes


async def test_create_persists_record(engine: AsyncEngine) -> None:
    repository = AuditEventRepository()

    async with _factory(engine)() as session:
        event = await repository.create(
            session,
            AuditEvent(actor="owner", action="login", outcome="success"),
        )
        await session.commit()
        event_id = event.id

    # A separate session proves the row reached the database, not just the identity map.
    async with _factory(engine)() as session:
        stored = await repository.get_by_id(session, event_id)
        assert stored is not None
        assert stored.actor == "owner"
        assert stored.action == "login"
        assert stored.outcome == "success"
        assert stored.created_at is not None
        assert await repository.count(session) == 1


async def test_get_by_id_missing_returns_none(engine: AsyncEngine) -> None:
    async with _factory(engine)() as session:
        assert await AuditEventRepository().get_by_id(session, 999_999) is None


async def test_get_all_and_delete(engine: AsyncEngine) -> None:
    repository = AuditEventRepository()

    async with _factory(engine)() as session:
        for index in range(3):
            await repository.create(
                session,
                AuditEvent(actor="owner", action=f"action_{index}", outcome="success"),
            )
        await session.commit()

        rows = await repository.get_all(session, limit=2, offset=0)
        assert len(rows) == 2

        await repository.delete(session, rows[0])
        await session.commit()
        assert await repository.count(session) == 2


async def test_find_recent_returns_newest_first(engine: AsyncEngine) -> None:
    repository = AuditEventRepository()

    async with _factory(engine)() as session:
        created = []
        for index in range(3):
            created.append(
                await repository.create(
                    session,
                    AuditEvent(
                        actor="owner",
                        action=f"event_{index}",
                        outcome="success",
                    ),
                )
            )
        await session.commit()
        expected_ids = [event.id for event in created]

    async with _factory(engine)() as session:
        recent = await repository.find_recent(session, limit=10)

    assert [event.id for event in recent] == sorted(expected_ids, reverse=True)
    assert [event.action for event in recent] == ["event_2", "event_1", "event_0"]


async def test_find_recent_respects_limit(engine: AsyncEngine) -> None:
    repository = AuditEventRepository()

    async with _factory(engine)() as session:
        for index in range(5):
            await repository.create(
                session,
                AuditEvent(actor="owner", action=f"limited_{index}", outcome="failure"),
            )
        await session.commit()

    async with _factory(engine)() as session:
        assert len(await repository.find_recent(session, limit=2)) == 2
