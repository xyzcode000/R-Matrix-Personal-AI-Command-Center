"""Stage A: the dev-only auto-session route.

Every acceptance point from the specification is covered here: the route does
not exist when the flag is off; it works when the flag is on in development on
loopback; the cookie it sets is a real session; CSRF is still enforced on writes
made with that session; a foreign origin gets a readable error; the app refuses
to start with the flag on outside a development loopback setup; a missing owner
answers 409 owner_missing; the audit event is written; the login rate limit
applies; health reports the flag.

The suite always runs with ``DEV_AUTO_SESSION`` forced off (see conftest), so
the flag-off case is the real app and the flag-on case mounts the same router on
the same app with the same settings object the handler reads.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.v1.auth import COOKIE_NAME
from app.api.v1.dev import install_dev_session_routes
from app.core.config import get_settings
from app.core.dev_session import DEV_SESSION_EXPIRY_SECONDS
from app.main import app
from app.models.audit import AuditEvent
from app.models.auth import Session

BACKEND_DIR = Path(__file__).resolve().parents[2]

DEV_URL = "/api/v1/dev/session"
SESSION_URL = "/api/v1/auth/session"
HEALTH_URL = "/api/v1/health"
BULK_DELETE_URL = "/api/v1/documents/bulk-delete"
TEST_ORIGIN = get_settings().allowed_origins[0]


def _mounted_routers(target) -> list:
    """The routers an app has actually included.

    FastAPI keeps an included router as one ``_IncludedRouter`` entry, so the
    individual route paths are not in ``app.router.routes``.
    """
    return [
        route.original_router
        for route in target.router.routes
        if getattr(route, "original_router", None) is not None
    ]


@pytest.fixture
def dev_session_on(monkeypatch):
    """Switch the flag on and mount the real route on the real app.

    The router is left mounted afterwards: once the monkeypatch is undone the
    handler itself refuses with 404, so a later test cannot use it. The flag-off
    test below runs first, against the app exactly as it was imported.
    """
    from app.api.v1 import dev as dev_module

    monkeypatch.setattr(dev_module.settings, "dev_auto_session", True)
    monkeypatch.setattr(dev_module.settings, "app_env", "development")
    monkeypatch.setattr(dev_module.settings, "app_host", "127.0.0.1")

    if dev_module.router not in _mounted_routers(app):
        assert install_dev_session_routes(app) is True
    yield


def _sessions(session_factory) -> list[Session]:
    async def _run() -> list[Session]:
        async with session_factory() as session:
            result = await session.execute(select(Session))
            return list(result.scalars().all())

    return asyncio.run(_run())


def _audit_events(session_factory) -> list[AuditEvent]:
    async def _run() -> list[AuditEvent]:
        async with session_factory() as session:
            result = await session.execute(
                select(AuditEvent).where(AuditEvent.action == "dev_session_created")
            )
            return list(result.scalars().all())

    return asyncio.run(_run())


# ------------------------------------------------------------ FLAG OFF (404)


def test_the_route_does_not_exist_when_the_flag_is_off(client) -> None:
    """Runs before the flag-on tests: the router is not in the imported app."""
    from app.api.v1 import dev as dev_module

    assert dev_module.router not in _mounted_routers(app)

    response = client.post(DEV_URL)

    assert response.status_code == 404


def test_install_adds_nothing_when_the_flag_is_off() -> None:
    bare = FastAPI()
    settings = SimpleNamespace(
        dev_auto_session=False,
        app_env="development",
        app_host="127.0.0.1",
    )

    added = install_dev_session_routes(bare, settings)

    assert added is False
    with TestClient(bare) as bare_client:
        assert bare_client.post(DEV_URL).status_code == 404


# ------------------------------------------------------- FLAG ON IT WORKS


def test_dev_session_creates_a_working_session(
    dev_session_on, client, owner, session_factory
) -> None:
    response = client.post(DEV_URL)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"authenticated", "expires_at", "csrf_token", "dev_session"}
    assert body["authenticated"] is True
    assert body["dev_session"] is True
    assert body["expires_at"].endswith("Z")
    assert len(body["csrf_token"]) == 64

    cookie_header = response.headers["set-cookie"].lower()
    assert COOKIE_NAME in cookie_header
    assert "httponly" in cookie_header
    assert "samesite=lax" in cookie_header
    assert response.cookies.get(COOKIE_NAME)

    status = client.get(SESSION_URL).json()
    assert status["valid"] is True
    assert status["owner_id"] == owner.id

    sessions = _sessions(session_factory)
    assert len(sessions) == 1
    lifetime = (sessions[0].expires_at - sessions[0].issued_at).total_seconds()
    assert lifetime == pytest.approx(DEV_SESSION_EXPIRY_SECONDS, abs=1)
    assert sessions[0].device_hint == "dev-auto-session"


def test_the_session_token_is_never_in_the_response_body(
    dev_session_on, client, owner
) -> None:
    body = client.post(DEV_URL).json()

    token = client.cookies.get(COOKIE_NAME)
    assert token
    assert token not in str(body)
    # The CSRF token is derived from the session token, so it is a new value.
    assert body["csrf_token"] != token


def test_csrf_is_still_enforced_on_a_write_with_that_session(
    dev_session_on, client, owner
) -> None:
    client.post(DEV_URL)

    # An id that does not exist keeps the check about CSRF only.
    refused = client.post(
        BULK_DELETE_URL,
        json={"ids": [999_999]},
        headers={"x-csrf-token": "0" * 64},
    )
    allowed = client.post(BULK_DELETE_URL, json={"ids": [999_999]})

    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "csrf_failed"
    assert allowed.status_code == 200, allowed.text


def test_a_foreign_origin_gets_a_readable_error(dev_session_on, client, owner) -> None:
    response = client.post(DEV_URL, headers={"origin": "http://evil.example"})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"
    assert "access-control-allow-origin" not in response.headers


def test_an_allowed_origin_can_read_the_session_response(
    dev_session_on, client, owner
) -> None:
    response = client.post(DEV_URL, headers={"origin": TEST_ORIGIN})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == TEST_ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"


# ------------------------------------------------------------ NO OWNER (409)


def test_without_an_owner_it_answers_409_owner_missing(
    dev_session_on, client, session_factory
) -> None:
    response = client.post(DEV_URL)

    assert response.status_code == 409
    body = response.json()
    assert body["error"]["code"] == "owner_missing"
    assert "scripts/bootstrap_owner.py" in body["error"]["message"]
    assert COOKIE_NAME not in response.headers.get("set-cookie", "")
    assert _sessions(session_factory) == []


# ------------------------------------------------------------------- AUDIT


def test_the_audit_event_is_written(
    dev_session_on, client, owner, session_factory
) -> None:
    client.post(DEV_URL)

    events = _audit_events(session_factory)
    assert len(events) == 1
    assert events[0].actor == "dev"
    assert events[0].outcome == "success"
    assert events[0].resource == "session"
    assert events[0].detail == f"owner_id={owner.id}"
    assert client.cookies.get(COOKIE_NAME) not in (events[0].detail or "")


# -------------------------------------------------------------- RATE LIMIT


def test_the_login_rate_limiter_applies(dev_session_on, client, owner) -> None:
    statuses = [client.post(DEV_URL).status_code for _ in range(11)]

    assert statuses[:10] == [200] * 10
    assert statuses[10] == 429
    assert client.post(DEV_URL).json()["error"]["code"] == "rate_limited"


# ------------------------------------------------------------------ HEALTH


def test_health_reports_the_flag(client) -> None:
    assert client.get(HEALTH_URL).json()["dev_auto_session"] is False

    from app import main as main_module

    main_module.settings.dev_auto_session = True
    try:
        assert client.get(HEALTH_URL).json()["dev_auto_session"] is True
    finally:
        main_module.settings.dev_auto_session = False


def test_health_reports_false_outside_development(client) -> None:
    from app import main as main_module

    main_module.settings.dev_auto_session = True
    main_module.settings.app_env = "production"
    try:
        assert client.get(HEALTH_URL).json()["dev_auto_session"] is False
    finally:
        main_module.settings.app_env = "development"
        main_module.settings.dev_auto_session = False


# ------------------------------------------------------- REFUSES TO START


def _import_app(tmp_path: Path, **overrides: str) -> subprocess.CompletedProcess:
    """Import app.main in a fresh process and return what happened."""
    env = dict(os.environ)
    env.update(
        {
            "APP_ENV": "development",
            "APP_HOST": "127.0.0.1",
            "APP_PORT": "8000",
            "SECRET_KEY": "stage-a-test-secret-key-0123456789",
            "DATABASE_URL": f"sqlite+aiosqlite:///{(tmp_path / 'startup.db').as_posix()}",
            "ALLOWED_ORIGINS": "http://localhost:3000",
            "DEV_AUTO_SESSION": "false",
            "TELEGRAM_BOT_TOKEN": "",
            "TELEGRAM_OWNER_CHAT_ID": "",
            "TELEGRAM_OWNER_USER_ID": "",
            "OLLAMA_WARM_UP_ON_STARTUP": "0",
        }
    )
    env.update(overrides)
    return subprocess.run(
        [sys.executable, "-c", "import app.main"],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def test_the_flag_off_imports_normally(tmp_path) -> None:
    result = _import_app(tmp_path)

    assert result.returncode == 0, result.stderr


def test_production_with_the_flag_refuses_to_start(tmp_path) -> None:
    result = _import_app(tmp_path, APP_ENV="production", DEV_AUTO_SESSION="true")

    assert result.returncode != 0
    assert "DEV_AUTO_SESSION" in result.stderr
    assert "APP_ENV" in result.stderr


def test_a_non_loopback_host_with_the_flag_refuses_to_start(tmp_path) -> None:
    result = _import_app(tmp_path, APP_HOST="0.0.0.0", DEV_AUTO_SESSION="true")

    assert result.returncode != 0
    assert "DEV_AUTO_SESSION" in result.stderr
    assert "APP_HOST" in result.stderr


def test_a_loopback_host_with_the_flag_starts(tmp_path) -> None:
    result = _import_app(tmp_path, APP_HOST="localhost", DEV_AUTO_SESSION="true")

    assert result.returncode == 0, result.stderr
