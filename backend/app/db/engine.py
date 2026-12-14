from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings

logger = logging.getLogger("r_matrix.db")

# create_async_engine only accepts async dialects, while DATABASE_URL keeps the
# plain (sync) scheme so the value stays portable. Map scheme -> async scheme.
_ASYNC_SCHEMES = {
    "sqlite": "sqlite+aiosqlite",
}


def normalize_database_url(database_url: str) -> str:
    """Return the URL rewritten to its async driver where one is known."""
    scheme, separator, rest = database_url.partition("://")
    if not separator:
        return database_url
    async_scheme = _ASYNC_SCHEMES.get(scheme)
    if async_scheme is None:
        return database_url
    return f"{async_scheme}://{rest}"


def mask_database_url(database_url: str) -> str:
    """Hide credentials so a database URL can be logged safely.

    SQLite URLs carry no credentials, so they are logged exactly as configured
    (the path stays visible).
    """
    scheme, separator, rest = database_url.partition("://")
    if not separator:
        return "***"
    netloc, slash, path = rest.partition("/")
    if "@" not in netloc:
        return database_url
    return f"{scheme}://***@{netloc.rsplit('@', 1)[-1]}{slash}{path}"


def _prepare_sqlite_directory(database_url: str) -> None:
    """Create the parent directory of the SQLite file on first use."""
    if not database_url.startswith("sqlite"):
        return
    _, separator, rest = database_url.partition(":///")
    if not separator or rest in ("", ":memory:") or rest.startswith("file:"):
        return
    Path(rest).expanduser().parent.mkdir(parents=True, exist_ok=True)


settings = get_settings()
DATABASE_URL = normalize_database_url(settings.database_url)
_prepare_sqlite_directory(DATABASE_URL)

_engine_options: dict[str, Any] = {"echo": False, "future": True}
if DATABASE_URL.startswith("sqlite"):
    # SQLite connections are not shared across threads; FastAPI runs handlers
    # in a threadpool, so the driver must allow cross-thread use.
    _engine_options["connect_args"] = {"check_same_thread": False}

engine: AsyncEngine = create_async_engine(DATABASE_URL, **_engine_options)

async_session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)

logger.info("Database URL: %s", mask_database_url(DATABASE_URL))


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Session factory for work that outlives a single request.

    FastAPI closes yield dependencies before a streaming body is consumed, so
    an SSE handler cannot reuse get_db's session. Exposed as a dependency so
    tests can override it the same way they override get_db.
    """
    return async_session_factory


async def dispose_engine() -> None:
    """Close every pooled connection at shutdown.

    Called once from the app's shutdown, so no SQLite connection outlives the
    event loop that opened it. Safe to call more than once, and a disposed
    engine opens new connections if a later request needs one.
    """
    try:
        await engine.dispose()
    except Exception as exc:  # noqa: BLE001 - shutdown must never raise
        logger.warning(
            "Database engine did not dispose cleanly (%s)", type(exc).__name__
        )


async def get_db() -> AsyncIterator[AsyncSession]:
    """Yield a session and always close it (FastAPI dependency generator).

    This must stay a plain async generator function: FastAPI drives yield
dependencies by iterating them, so an ``@asynccontextmanager`` wrapper raises
    TypeError at request time.

    No tables are created here and nothing is committed: schema comes from the
    models plus Alembic, transactions belong to the caller. An exception rolls
    the session back before it is closed, so a failed request cannot leave
    partial writes pending on the connection.
    """
    session = async_session_factory()
    try:
        yield session
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()
