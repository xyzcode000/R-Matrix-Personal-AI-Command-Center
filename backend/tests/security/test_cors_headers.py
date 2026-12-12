"""CORS must reach every response, including the ones no route produced.

M9.6 put CORS inside the CSRF layer, so a refused write answered 403 with no
Access-Control-Allow-Origin and Edge reported "Failed to fetch" instead of
showing the csrf_failed body. These tests pin the new order.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.v1.auth import COOKIE_NAME
from app.core.config import get_settings
from app.core.security import hash_otp
from app.main import app
from app.models import OTPChallenge
from app.repositories.chat import ConversationRepository

TEST_USERNAME = "owner"
TEST_PASSWORD = "test-owner-password-2026"
OTP_CODE = "445566"

ALLOWED_ORIGIN = get_settings().allowed_origins[0]
EVIL_ORIGIN = "http://evil.example"

LOGIN_URL = "/api/v1/auth/login"
VERIFY_URL = "/api/v1/auth/verify-otp"
CONVERSATIONS_URL = "/api/v1/conversations"
MEMORY_URL = "/api/v1/memory"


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


def _authenticate(client: TestClient, session_factory) -> str:
    start = client.post(
        LOGIN_URL, json={"username": TEST_USERNAME, "password": TEST_PASSWORD}
    )
    assert start.status_code == 200
    _set_known_otp(session_factory)

    verified = client.post(
        VERIFY_URL,
        json={"challenge_id": start.json()["challenge_id"], "otp_code": OTP_CODE},
    )
    assert verified.status_code == 200
    token = client.cookies.get(COOKIE_NAME)
    assert token
    return token


def _cookie_only_client(token: str, origin: str) -> TestClient:
    """A raw client: only the cookie and an Origin, so no CSRF header is sent."""
    raw = TestClient(app)
    raw.cookies.set(COOKIE_NAME, token)
    raw.headers["Origin"] = origin
    return raw


def test_csrf_rejection_is_readable_for_an_allowed_origin(
    client, owner, session_factory
) -> None:
    token = _authenticate(client, session_factory)

    response = _cookie_only_client(token, ALLOWED_ORIGIN).post(
        CONVERSATIONS_URL, json={"title": "no token"}
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"


def test_csrf_rejection_gives_an_evil_origin_no_cors_headers(
    client, owner, session_factory
) -> None:
    token = _authenticate(client, session_factory)

    response = _cookie_only_client(token, EVIL_ORIGIN).post(
        CONVERSATIONS_URL, json={"title": "no token"}
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"
    assert "access-control-allow-origin" not in response.headers


def test_401_carries_cors_headers_but_no_error_leak(client) -> None:
    response = client.get(CONVERSATIONS_URL, headers={"Origin": ALLOWED_ORIGIN})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_error"
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN


def test_422_carries_cors_headers(client, owner, session_factory) -> None:
    _authenticate(client, session_factory)

    response = client.post(MEMORY_URL, json={"content": "", "category": "nope"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN


def test_429_carries_cors_headers(client, owner) -> None:
    responses = [
        client.post(
            LOGIN_URL, json={"username": TEST_USERNAME, "password": "wrong-password"}
        )
        for _ in range(11)
    ]

    assert responses[-1].status_code == 429
    assert responses[-1].json()["error"]["code"] == "rate_limited"
    assert responses[-1].headers["access-control-allow-origin"] == ALLOWED_ORIGIN


def test_500_carries_cors_headers(client, owner, session_factory, monkeypatch) -> None:
    _authenticate(client, session_factory)

    def _explode(self, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        raise RuntimeError("repository exploded")

    monkeypatch.setattr(ConversationRepository, "get_by_owner", _explode)

    response = client.get(CONVERSATIONS_URL)

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "internal_error"
    assert set(body["error"]) == {"code", "message", "correlation_id"}
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    # The security headers ride along too: the 500 guard is inside them.
    assert response.headers["x-content-type-options"] == "nosniff"
