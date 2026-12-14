from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Iterator

# Set before app.main is imported: the startup warm-up would otherwise load the
# real Ollama models on every test that opens the lifespan.
os.environ.setdefault("OLLAMA_WARM_UP_ON_STARTUP", "0")
# Forced, not setdefault: the suite always tests the shipped default (no dev
# session route). A developer's .env or shell must not put an unauthenticated
# route into every test app. The flag-on tests mount the same router themselves.
os.environ["DEV_AUTO_SESSION"] = "false"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.api.v1.auth import COOKIE_NAME
from app.core.browser_security import csrf_token
from app.core.config import get_settings
from app.core.errors import ServiceUnavailableError
from app.core.rate_limit import login_limiter, otp_limiter
from app.db import get_db, get_session_factory
from app.main import app
from app.models import Base
from app.services.auth.bootstrap import bootstrap_owner

TEST_USERNAME = "owner"
TEST_PASSWORD = "test-owner-password-2026"
# The origin a browser would send. Tests must match ALLOWED_ORIGINS, otherwise
# every write would be refused by the CSRF check.
TEST_ORIGIN = get_settings().allowed_origins[0]


class BrowserTestClient(TestClient):
    """A TestClient that sends the two headers a real browser sends.

    M9.6 refuses every cookie-authenticated write with no Origin and no
    X-CSRF-Token. Without this helper each existing test would have to add
    those headers by hand. The token is derived from the session cookie, so it
    is rebuilt on every request from the cookie the client holds at that moment
    (the cookie only exists after verify-otp).

    A test can still override either header by passing it explicitly, which is
    how the rejection tests work.
    """

    def build_request(self, method, url, **kwargs):  # noqa: ANN001, ANN003
        headers = dict(kwargs.pop("headers", None) or {})
        present = {key.lower() for key in headers}
        if "origin" not in present:
            headers["origin"] = TEST_ORIGIN
        if "x-csrf-token" not in present:
            cookies = kwargs.get("cookies") or self.cookies
            token = cookies.get(COOKIE_NAME) if cookies else None
            secret = getattr(self.app.state, "csrf_secret", None)
            if token and secret:
                headers["x-csrf-token"] = csrf_token(secret, token)
        kwargs["headers"] = headers
        return super().build_request(method, url, **kwargs)


@pytest.fixture(autouse=True)
def offline_embeddings(monkeypatch):
    """No test may call Ollama for embeddings.

    Without this, a running Ollama would make every upload depend on a real
    model and slow the suite down. Tests that need vectors patch embed()
    again themselves, inside the test body, which wins over this stub.
    """
    from app.services.ai.ollama_provider import OllamaProvider

    async def _unavailable(
        self, texts, model=None, timeout=120.0
    ) -> list[list[float]]:
        raise ServiceUnavailableError("Embeddings are disabled in tests.")

    monkeypatch.setattr(OllamaProvider, "embed", _unavailable)


def make_engine(url: str) -> AsyncEngine:
    # NullPool keeps every connection owned by the event loop that uses it,
    # which matters because TestClient runs the app on its own loop.
    return create_async_engine(
        url,
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )


@pytest.fixture
def db_url(tmp_path) -> str:
    return f"sqlite+aiosqlite:///{(tmp_path / 'auth_test.db').as_posix()}"


@pytest.fixture
def session_factory(db_url: str) -> Iterator[async_sessionmaker[AsyncSession]]:
    setup_engine = make_engine(db_url)

    async def _setup() -> None:
        async with setup_engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        await setup_engine.dispose()

    asyncio.run(_setup())

    run_engine = make_engine(db_url)
    factory = async_sessionmaker(run_engine, expire_on_commit=False, autoflush=False)
    yield factory
    asyncio.run(run_engine.dispose())


@pytest.fixture
def owner(session_factory: async_sessionmaker[AsyncSession]):
    async def _bootstrap():
        async with session_factory() as session:
            return await bootstrap_owner(
                session,
                display_name="Test Owner",
                username=TEST_USERNAME,
                password=TEST_PASSWORD,
                telegram_chat_id="",
            )

    return asyncio.run(_bootstrap())


@pytest.fixture
def client(
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch,
) -> Iterator[TestClient]:
    from app.services.auth import auth_service as auth_service_module

    # Tests must never call the real Telegram API.
    monkeypatch.setattr(auth_service_module.settings, "telegram_bot_token", "")
    monkeypatch.setattr(auth_service_module.settings, "telegram_owner_chat_id", "")
    monkeypatch.setattr(auth_service_module.settings, "app_env", "development")

    async def _override_get_db() -> AsyncIterator[AsyncSession]:
        session = session_factory()
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

    app.dependency_overrides[get_db] = _override_get_db
    # Streaming routes open their own session from this factory.
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    login_limiter.reset()
    otp_limiter.reset()
    try:
        with BrowserTestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_session_factory, None)
        login_limiter.reset()
        otp_limiter.reset()
