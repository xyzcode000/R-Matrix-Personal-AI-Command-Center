from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.browser_security import csrf_token
from app.core.config import get_settings
from app.core.errors import AuthenticationError, RateLimitError
from app.core.rate_limit import login_limiter, otp_limiter
from app.core.security import SESSION_COOKIE_NAME, SESSION_EXPIRY_SECONDS
from app.db import get_db
from app.services.auth.auth_service import AuthService

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

settings = get_settings()

COOKIE_NAME = SESSION_COOKIE_NAME


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=200)


class VerifyOTPRequest(BaseModel):
    challenge_id: int
    otp_code: str = Field(min_length=1, max_length=10)


def _client_ip(request: Request) -> str:
    if request.client is None:
        return "unknown"
    return request.client.host


def _device_hint(request: Request) -> str | None:
    hint = request.headers.get("user-agent")
    return hint[:200] if hint else None


@router.post("/login")
async def login(
    payload: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict:
    if not await login_limiter.is_allowed(_client_ip(request)):
        raise RateLimitError("Too many login attempts. Try again later.")

    return await AuthService().login_step1(
        db,
        payload.username,
        payload.password,
        device_hint=_device_hint(request),
    )


@router.post("/verify-otp")
async def verify_otp(
    payload: VerifyOTPRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict:
    if not await otp_limiter.is_allowed(_client_ip(request)):
        raise RateLimitError("Too many OTP attempts. Try again later.")

    result = await AuthService().login_step2(
        db,
        payload.challenge_id,
        payload.otp_code,
        device_hint=_device_hint(request),
    )

    response.set_cookie(
        key=COOKIE_NAME,
        value=result["session_token"],
        httponly=True,
        samesite="lax",
        secure=settings.app_env == "production",
        max_age=SESSION_EXPIRY_SECONDS,
        path="/",
    )
    # The browser needs this token to send back in X-CSRF-Token on every write.
    # It is derived from the session token, so it never leaves this response
    # unless the client chooses to keep it in memory.
    return {
        "authenticated": True,
        "expires_at": result["expires_at"],
        "csrf_token": csrf_token(settings.secret_key, result["session_token"]),
    }


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict:
    token = request.cookies.get(COOKIE_NAME)
    if token:
        await AuthService().logout(db, token)

    response.delete_cookie(key=COOKIE_NAME, path="/")
    return {"logged_out": True}


@router.get("/session")
async def session_status(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return {"valid": False}

    try:
        session_obj = await AuthService().get_current_session(db, token)
    except AuthenticationError:
        return {"valid": False}

    return {
        "valid": True,
        "owner_id": session_obj.owner_id,
        "expires_at": session_obj.expires_at.isoformat() + "Z",
        # Returned again so a reloaded page can rebuild its write requests.
        "csrf_token": csrf_token(settings.secret_key, token),
    }
