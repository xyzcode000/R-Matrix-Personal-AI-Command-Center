from __future__ import annotations

import asyncio
import inspect
import time
from datetime import timedelta

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.v1.auth import COOKIE_NAME
from app.api.v1.deps import require_auth
from app.core.errors import register_error_handlers
from app.core.rate_limit import login_limiter, otp_limiter
from app.core.security import hash_otp, utcnow_naive
from app.db import get_db
from app.models import OTPChallenge, Session

TEST_USERNAME = "owner"
TEST_PASSWORD = "test-owner-password-2026"

LOGIN_URL = "/api/v1/auth/login"
VERIFY_URL = "/api/v1/auth/verify-otp"
LOGOUT_URL = "/api/v1/auth/logout"
SESSION_URL = "/api/v1/auth/session"

OTP_CODE = "246810"
WRONG_OTP = "111111"


def _login(client: TestClient, username: str = TEST_USERNAME, password: str = TEST_PASSWORD):
    return client.post(LOGIN_URL, json={"username": username, "password": password})


def _latest_challenge(session_factory):
    async def _run():
        async with session_factory() as session:
            statement = select(OTPChallenge).order_by(OTPChallenge.id.desc()).limit(1)
            result = await session.execute(statement)
            return result.scalars().first()

    return asyncio.run(_run())


def _set_known_otp(session_factory, code: str = OTP_CODE) -> None:
    async def _run() -> None:
        async with session_factory() as session:
            statement = select(OTPChallenge).order_by(OTPChallenge.id.desc()).limit(1)
            result = await session.execute(statement)
            challenge = result.scalars().first()
            challenge.hashed_code = hash_otp(code)
            await session.commit()

    asyncio.run(_run())


def _expire_latest_otp(session_factory) -> None:
    async def _run() -> None:
        async with session_factory() as session:
            statement = select(OTPChallenge).order_by(OTPChallenge.id.desc()).limit(1)
            result = await session.execute(statement)
            challenge = result.scalars().first()
            challenge.expires_at = utcnow_naive() - timedelta(minutes=1)
            await session.commit()

    asyncio.run(_run())


def _authenticate(client: TestClient, session_factory) -> str:
    start = _login(client)
    assert start.status_code == 200
    challenge_id = start.json()["challenge_id"]
    _set_known_otp(session_factory, OTP_CODE)

    verified = client.post(
        VERIFY_URL,
        json={"challenge_id": challenge_id, "otp_code": OTP_CODE},
    )
    assert verified.status_code == 200
    token = client.cookies.get(COOKIE_NAME)
    assert token
    return token


# ---------------------------------------------------------------- LOGIN


def test_login_with_valid_credentials_returns_challenge(client, owner) -> None:
    response = _login(client)

    assert response.status_code == 200
    body = response.json()
    assert body["otp_required"] is True
    assert isinstance(body["challenge_id"], int)


def test_login_with_wrong_password_returns_401(client, owner) -> None:
    response = _login(client, password="definitely-not-the-password")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_error"


def test_login_with_unknown_username_returns_401(client, owner) -> None:
    response = _login(client, username="nobody")

    assert response.status_code == 401


def test_login_timing_is_comparable_for_bad_password_and_unknown_user(
    client, owner
) -> None:
    start = time.perf_counter()
    _login(client, username="ghost-user", password="whatever-password")
    unknown_elapsed = time.perf_counter() - start

    start = time.perf_counter()
    _login(client, password="whatever-password")
    wrong_elapsed = time.perf_counter() - start

    assert unknown_elapsed > 0.08
    assert wrong_elapsed > 0.08


def test_sixth_wrong_password_reports_lockout(client, owner) -> None:
    statuses = []
    bodies = []
    for _ in range(6):
        response = _login(client, password="definitely-not-the-password")
        statuses.append(response.status_code)
        bodies.append(response.json())

    assert statuses[:5] == [401] * 5
    assert statuses[5] == 401
    assert "locked" in bodies[5]["error"]["message"].lower()


# ------------------------------------------------------------------ OTP


def test_verify_otp_with_correct_code_sets_session_cookie(
    client, owner, session_factory
) -> None:
    start = _login(client)
    challenge_id = start.json()["challenge_id"]
    _set_known_otp(session_factory, OTP_CODE)

    response = client.post(
        VERIFY_URL,
        json={"challenge_id": challenge_id, "otp_code": OTP_CODE},
    )

    assert response.status_code == 200
    assert response.json()["authenticated"] is True
    cookie_header = response.headers["set-cookie"].lower()
    assert COOKIE_NAME in cookie_header
    assert "httponly" in cookie_header
    assert response.cookies.get(COOKIE_NAME)


def test_verify_otp_with_wrong_code_returns_401(client, owner, session_factory) -> None:
    start = _login(client)
    challenge_id = start.json()["challenge_id"]
    _set_known_otp(session_factory, OTP_CODE)

    response = client.post(
        VERIFY_URL,
        json={"challenge_id": challenge_id, "otp_code": WRONG_OTP},
    )

    assert response.status_code == 401
    assert COOKIE_NAME not in response.headers.get("set-cookie", "")


def test_verify_otp_expired_challenge_returns_401(client, owner, session_factory) -> None:
    start = _login(client)
    challenge_id = start.json()["challenge_id"]
    _set_known_otp(session_factory, OTP_CODE)
    _expire_latest_otp(session_factory)

    response = client.post(
        VERIFY_URL,
        json={"challenge_id": challenge_id, "otp_code": OTP_CODE},
    )

    assert response.status_code == 401
    assert "expired" in response.json()["error"]["message"].lower()


def test_verify_otp_consumed_challenge_is_rejected(client, owner, session_factory) -> None:
    start = _login(client)
    challenge_id = start.json()["challenge_id"]
    _set_known_otp(session_factory, OTP_CODE)

    first = client.post(
        VERIFY_URL,
        json={"challenge_id": challenge_id, "otp_code": OTP_CODE},
    )
    second = client.post(
        VERIFY_URL,
        json={"challenge_id": challenge_id, "otp_code": OTP_CODE},
    )

    assert first.status_code == 200
    assert second.status_code == 401


def test_otp_brute_force_is_capped(client, owner, session_factory) -> None:
    start = _login(client)
    challenge_id = start.json()["challenge_id"]
    _set_known_otp(session_factory, OTP_CODE)

    statuses = []
    bodies = []
    for _ in range(6):
        # Reset the per-IP limiter so this test exercises the challenge's own
        # attempt counter rather than the outer rate limit.
        otp_limiter.reset()
        response = client.post(
            VERIFY_URL,
            json={"challenge_id": challenge_id, "otp_code": WRONG_OTP},
        )
        statuses.append(response.status_code)
        bodies.append(response.json())

    assert statuses == [401] * 6
    assert "too many" in bodies[-1]["error"]["message"].lower()


# -------------------------------------------------------------- SESSION


def test_session_with_valid_cookie(client, owner, session_factory) -> None:
    token = _authenticate(client, session_factory)

    response = client.get(SESSION_URL, cookies={COOKIE_NAME: token})

    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is True
    assert body["owner_id"] == owner.id
    assert body["expires_at"].endswith("Z")


def test_session_without_cookie(client, owner) -> None:
    response = client.get(SESSION_URL)

    assert response.status_code == 200
    assert response.json() == {"valid": False}


def test_session_with_fabricated_token(client, owner) -> None:
    response = client.get(SESSION_URL, cookies={COOKIE_NAME: "a" * 64})

    assert response.status_code == 200
    assert response.json() == {"valid": False}


def test_session_invalid_after_logout(client, owner, session_factory) -> None:
    _authenticate(client, session_factory)

    logout_response = client.post(LOGOUT_URL)
    session_response = client.get(SESSION_URL)

    assert logout_response.status_code == 200
    assert logout_response.json() == {"logged_out": True}
    assert session_response.json() == {"valid": False}


# ------------------------------------------------------- SECURITY SHAPE


def test_login_response_carries_no_secrets(client, owner) -> None:
    body = _login(client).json()

    assert set(body) == {"otp_required", "challenge_id"}
    serialized = str(body).lower()
    for forbidden in ("password", "hash", "token"):
        assert forbidden not in serialized


def test_all_auth_errors_use_the_error_envelope(client, owner) -> None:
    responses = [
        _login(client, password="definitely-not-the-password"),
        client.post(VERIFY_URL, json={"challenge_id": 999_999, "otp_code": "000000"}),
        client.post(LOGIN_URL, json={"username": ""}),
    ]

    login_limiter.reset()
    burst = [
        client.post(LOGIN_URL, json={"username": "ghost", "password": "x" * 16})
        for _ in range(12)
    ]
    responses.extend(burst)
    assert any(response.status_code == 429 for response in burst)

    for response in responses:
        assert 400 <= response.status_code < 500
        body = response.json()
        assert set(body) == {"error"}
        assert set(body["error"]) == {"code", "message", "correlation_id"}
        assert all(body["error"].values())


# ----------------------------------------------------------- RATE LIMIT


def test_eleventh_rapid_login_is_rate_limited(client, owner) -> None:
    statuses = [
        client.post(LOGIN_URL, json={"username": "ghost", "password": "x" * 16}).status_code
        for _ in range(11)
    ]

    assert statuses[:10] == [401] * 10
    assert statuses[10] == 429


def test_sixth_rapid_otp_attempt_is_rate_limited(client, owner) -> None:
    statuses = [
        client.post(VERIFY_URL, json={"challenge_id": 999_999, "otp_code": "000000"}).status_code
        for _ in range(6)
    ]

    assert statuses[:5] == [401] * 5
    assert statuses[5] == 429


# ---------------------------------------------------------- REQUIRE_AUTH


def _protected_app(session_factory) -> FastAPI:
    test_app = FastAPI()
    register_error_handlers(test_app)

    async def _override_get_db():
        session = session_factory()
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

    test_app.dependency_overrides[get_db] = _override_get_db

    @test_app.get("/protected")
    async def protected(session: Session = Depends(require_auth)) -> dict:
        return {"owner_id": session.owner_id}

    return test_app


def test_get_db_is_an_async_generator_dependency() -> None:
    """Guards the live-endpoint TypeError: FastAPI iterates yield dependencies.

    An @asynccontextmanager wrapper only fails when a real request runs, which
    dependency overrides in these tests would otherwise hide.
    """
    assert inspect.isasyncgenfunction(get_db)


def test_require_auth_rejects_missing_cookie(session_factory, owner) -> None:
    with TestClient(_protected_app(session_factory)) as mini_client:
        response = mini_client.get("/protected")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_error"


def test_require_auth_accepts_valid_session(client, owner, session_factory) -> None:
    token = _authenticate(client, session_factory)

    with TestClient(_protected_app(session_factory)) as mini_client:
        response = mini_client.get("/protected", cookies={COOKIE_NAME: token})

    assert response.status_code == 200
    assert response.json() == {"owner_id": owner.id}
