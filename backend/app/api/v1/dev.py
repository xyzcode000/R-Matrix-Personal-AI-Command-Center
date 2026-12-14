"""Dev-only route that creates a real session without login (temporary).

Registered only when ``DEV_AUTO_SESSION`` is on in a development environment on
a loopback host. It creates an ordinary session row and sets the ordinary
cookie, so every other route, the CSRF check and ``require_auth`` behave exactly
as they do after a real login. Delete this module when the login screen ships.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.browser_security import csrf_token
from app.core.config import get_settings
from app.core.dev_session import (
    DEV_SESSION_EXPIRY_SECONDS,
    dev_auto_session_is_enabled,
)
from app.core.errors import ConflictError, NotFoundError, RateLimitError
from app.core.rate_limit import login_limiter
from app.core.security import (
    SESSION_COOKIE_NAME,
    generate_session_token,
    utcnow_naive,
)
from app.db import get_db
from app.models.audit import AuditEvent
from app.models.auth import Session
from app.repositories.audit import AuditEventRepository
from app.repositories.auth import OwnerProfileRepository, SessionRepository

logger = logging.getLogger("r_matrix.dev_session")

router = APIRouter(prefix="/api/v1/dev", tags=["dev"])

settings = get_settings()

OWNER_MISSING_MESSAGE = (
    "No owner account exists. Create one with scripts/bootstrap_owner.py."
)


def _client_ip(request: Request) -> str:
    if request.client is None:
        return "unknown"
    return request.client.host


def _device_hint(request: Request) -> str | None:
    """Record that this session came from the dev route, never the user agent."""
    return "dev-auto-session"


async def _record_audit(db: AsyncSession, owner_id: int) -> None:
    """Commit the audit event on its own; a failure never breaks the session."""
    try:
        await AuditEventRepository().create(
            db,
            AuditEvent(
                actor="dev",
                action="dev_session_created",
                resource="session",
                outcome="success",
                detail=f"owner_id={owner_id}",
            ),
        )
        await db.commit()
    except Exception:  # noqa: BLE001 - the session itself already exists
        await db.rollback()
        logger.warning("Audit event could not be written: action=dev_session_created")


@router.post("/session")
async def create_dev_session(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Create a real 12-hour session for the owner, with no password.

    The CSRF middleware checks the Origin of this request and needs no token
    (there is no session before it) — the same rule as ``/auth/login``.
    """
    # Defence in depth: the route is normally absent when the flag is off.
    if not dev_auto_session_is_enabled(settings):
        raise NotFoundError("Not found.")

    if not await login_limiter.is_allowed(_client_ip(request)):
        raise RateLimitError("Too many session requests. Try again later.")

    owner = await OwnerProfileRepository().get_first(db)
    if owner is None:
        raise ConflictError(OWNER_MISSING_MESSAGE, code="owner_missing")

    session_token = generate_session_token()
    issued_at = utcnow_naive()
    expires_at = issued_at + timedelta(seconds=DEV_SESSION_EXPIRY_SECONDS)
    await SessionRepository().create(
        db,
        Session(
            owner_id=owner.id,
            session_token=session_token,
            issued_at=issued_at,
            expires_at=expires_at,
            device_hint=_device_hint(request),
        ),
    )
    await db.commit()

    # Same cookie and flags as a real login; only the lifetime differs.
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_token,
        httponly=True,
        samesite="lax",
        secure=settings.app_env == "production",
        max_age=DEV_SESSION_EXPIRY_SECONDS,
        path="/",
    )

    logger.warning(
        "Development session created without login | owner_id=%s | expires_at=%s",
        owner.id,
        expires_at.isoformat(),
    )
    await _record_audit(db, owner.id)

    return {
        "authenticated": True,
        "expires_at": expires_at.isoformat() + "Z",
        "csrf_token": csrf_token(settings.secret_key, session_token),
        "dev_session": True,
    }


def install_dev_session_routes(target, settings_obj=None) -> bool:
    """Add the route to ``target`` only when the flag and its guards allow it.

    Returns True when the router was added. With the flag off nothing is added,
    so ``POST /api/v1/dev/session`` does not exist at all and answers 404.
    """
    active = settings_obj if settings_obj is not None else settings
    if not dev_auto_session_is_enabled(active):
        return False
    target.include_router(router)
    return True
