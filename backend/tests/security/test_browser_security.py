from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.v1.auth import COOKIE_NAME
from app.core.browser_security import add_browser_security, csrf_token
from app.core.config import get_settings
from app.core.security import hash_otp
from app.main import app
from app.models import OTPChallenge

TEST_USERNAME = "owner"
TEST_PASSWORD = "test-owner-password-2026"
OTP_CODE = "112233"

ALLOWED_ORIGIN = get_settings().allowed_origins[0]
EVIL_ORIGIN = "http://evil.example"

LOGIN_URL = "/api/v1/auth/login"
VERIFY_URL = "/api/v1/auth/verify-otp"
SESSION_URL = "/api/v1/auth/session"
CONVERSATIONS_URL = "/api/v1/conversations"
UPLOAD_URL = "/api/v1/documents/upload"
WEBHOOK_URL = "/api/v1/telegram/webhook"

ENVELOPE_KEYS = {"code", "message", "correlation_id"}


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    """Keep an accepted upload inside the test, never in the real vault."""
    from app.services.documents import storage as storage_module

    monkeypatch.setattr(
        storage_module.settings, "file_storage_root", str(tmp_path / "file_storage")
    )
    return tmp_path / "file_storage"


def _set_known_otp(session_factory) -> None:
    async def _run() -> None:
        async with session_factory() as session:
            result = await session.execute(
                select(OTPChallenge).order_by(OTPChallenge.id.desc()).limit(1)
            )
            challenge = result.scalars().first()
            challenge.hashed_code = hash_otp(OTP_CODE)
            await session.commit()

    asyncio.run(_run())


def _login_and_verify(client: TestClient, session_factory) -> tuple[str, str]:
    start = client.post(
        LOGIN_URL, json={"username": TEST_USERNAME, "password": TEST_PASSWORD}
    )
    assert start.status_code == 200
    challenge_id = start.json()["challenge_id"]
    _set_known_otp(session_factory)

    verified = client.post(
        VERIFY_URL, json={"challenge_id": challenge_id, "otp_code": OTP_CODE}
    )
    assert verified.status_code == 200
    token = client.cookies.get(COOKIE_NAME)
    assert token
    return token, verified.json()["csrf_token"]


def _authenticate(client: TestClient, session_factory) -> str:
    return _login_and_verify(client, session_factory)[0]


def _csrf_for(session_token: str) -> str:
    return csrf_token(app.state.csrf_secret, session_token)


def _cookie_only_client(
    token: str, origin: str | None = ALLOWED_ORIGIN
) -> TestClient:
    """A client that sends only the cookie, so the CSRF header is truly absent."""
    raw = TestClient(app)
    raw.cookies.set(COOKIE_NAME, token)
    if origin is not None:
        raw.headers["Origin"] = origin
    return raw


def _assert_csrf_failed(response) -> None:
    assert response.status_code == 403
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == ENVELOPE_KEYS
    assert body["error"]["code"] == "csrf_failed"
    assert all(body["error"].values())


# ----------------------------------------------------------------- CORS


def test_preflight_from_allowed_origin_is_allowed(client) -> None:
    response = client.options(
        CONVERSATIONS_URL,
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"
    methods = response.headers["access-control-allow-methods"]
    assert "POST" in methods and "DELETE" in methods and "PATCH" in methods
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "content-type" in allowed_headers
    assert "x-csrf-token" in allowed_headers


def test_preflight_from_unknown_origin_is_denied(client) -> None:
    response = client.options(
        CONVERSATIONS_URL,
        headers={
            "Origin": EVIL_ORIGIN,
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


# ----------------------------------------------------------------- CSRF


def test_evil_origin_with_a_valid_cookie_is_rejected(
    client, owner, session_factory
) -> None:
    token = _authenticate(client, session_factory)

    response = client.post(
        CONVERSATIONS_URL,
        json={"title": "should not exist"},
        headers={"Origin": EVIL_ORIGIN, "X-CSRF-Token": _csrf_for(token)},
    )

    _assert_csrf_failed(response)


def test_missing_csrf_token_is_rejected(client, owner, session_factory) -> None:
    token = _authenticate(client, session_factory)

    raw = _cookie_only_client(token)
    response = raw.post(CONVERSATIONS_URL, json={"title": "no token"})

    _assert_csrf_failed(response)


def test_wrong_csrf_token_is_rejected(client, owner, session_factory) -> None:
    _authenticate(client, session_factory)

    response = client.post(
        CONVERSATIONS_URL,
        json={"title": "wrong token"},
        headers={"X-CSRF-Token": "0" * 64},
    )

    _assert_csrf_failed(response)


def test_csrf_token_from_another_session_is_rejected(
    client, owner, session_factory
) -> None:
    _authenticate(client, session_factory)

    second_client = TestClient(app)
    second_client.headers["Origin"] = ALLOWED_ORIGIN
    other_token, other_csrf = _login_and_verify(second_client, session_factory)
    assert other_csrf == _csrf_for(other_token)

    response = client.post(
        CONVERSATIONS_URL,
        json={"title": "borrowed token"},
        headers={"X-CSRF-Token": other_csrf},
    )

    _assert_csrf_failed(response)


def test_request_with_origin_and_token_succeeds(client, owner, session_factory) -> None:
    token = _authenticate(client, session_factory)

    response = client.post(CONVERSATIONS_URL, json={"title": "csrf pass"})

    assert response.status_code == 200
    assert _csrf_for(token)


def test_get_requests_need_no_token(client, owner, session_factory) -> None:
    token = _authenticate(client, session_factory)

    raw = _cookie_only_client(token)
    response = raw.get(CONVERSATIONS_URL)

    assert response.status_code == 200


def test_telegram_webhook_is_exempt(client, owner) -> None:
    """The webhook has its own secret and Telegram sends no Origin."""
    raw = TestClient(app)
    response = raw.post(WEBHOOK_URL, json={"update_id": 1})

    assert response.status_code == 403
    assert response.json() == {"ok": False}
    assert "error" not in response.json()


def test_multipart_upload_is_protected(client, owner, session_factory) -> None:
    token = _authenticate(client, session_factory)
    files = {"file": ("note.txt", b"hello csrf", "text/plain")}

    raw = _cookie_only_client(token)
    rejected = raw.post(UPLOAD_URL, files=files)

    _assert_csrf_failed(rejected)

    accepted = client.post(UPLOAD_URL, files=files)
    # 202: accepted and queued. Extraction runs in a background job.
    assert accepted.status_code == 202
    assert accepted.json()["status"] == "processing"


def test_verify_otp_and_session_return_the_same_csrf_token(
    client, owner, session_factory
) -> None:
    token, response_token = _login_and_verify(client, session_factory)

    assert response_token == _csrf_for(token)
    session_body = client.get(SESSION_URL).json()
    assert session_body["valid"] is True
    assert session_body["csrf_token"] == response_token
    assert session_body["csrf_token"] != token


def test_session_without_cookie_returns_no_token(client, owner) -> None:
    body = client.get(SESSION_URL).json()

    assert body == {"valid": False}


# ------------------------------------------------------ SECURITY HEADERS


def test_security_headers_are_present_on_every_response(client) -> None:
    response = client.get("/health")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["permissions-policy"] == (
        "camera=(), microphone=(), geolocation=()"
    )
    assert response.headers["content-security-policy"] == (
        "default-src 'none'; frame-ancestors 'none'"
    )
    # Development is plain HTTP, so HSTS must not be announced.
    assert "strict-transport-security" not in response.headers


def test_security_headers_are_present_on_rejected_requests(
    client, owner, session_factory
) -> None:
    token = _authenticate(client, session_factory)

    raw = _cookie_only_client(token)
    response = raw.post(CONVERSATIONS_URL, json={"title": "no"})

    _assert_csrf_failed(response)
    assert response.headers["x-frame-options"] == "DENY"


def test_api_responses_are_not_cached(client) -> None:
    response = client.get(SESSION_URL)

    assert response.headers["cache-control"] == "no-store"


# --------------------------------------------------------------- STARTUP


class _StubSettings:
    def __init__(self, *, origins: list[str], app_env: str = "development") -> None:
        self.allowed_origins = origins
        self.secret_key = "s" * 64
        self.app_env = app_env


def test_wildcard_origin_refuses_to_start() -> None:
    with pytest.raises(RuntimeError, match=r"\*"):
        add_browser_security(FastAPI(), _StubSettings(origins=["*"]))


def test_empty_origin_list_refuses_to_start() -> None:
    with pytest.raises(RuntimeError):
        add_browser_security(FastAPI(), _StubSettings(origins=[]))


def test_hsts_is_only_announced_in_production() -> None:
    production = FastAPI()
    add_browser_security(
        production,
        _StubSettings(origins=["https://app.example"], app_env="production"),
    )

    @production.get("/ping")
    async def ping() -> dict:
        return {"ok": True}

    with TestClient(production) as prod_client:
        response = prod_client.get("/ping", headers={"Origin": "https://app.example"})

    assert response.status_code == 200
    assert "strict-transport-security" in response.headers
