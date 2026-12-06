from __future__ import annotations

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import COOKIE_NAME
from app.core.errors import AuthenticationError
from app.db import get_db
from app.models.auth import Session
from app.services.auth.auth_service import AuthService


async def require_auth(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Session:
    """Return the live session behind the request cookie, or 401.

    Raises AuthenticationError (not HTTPException) so the 401 keeps the same
    {"error": {code, message, correlation_id}} envelope as every other 4xx.
    """
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise AuthenticationError("Authentication is required.")

    return await AuthService().get_current_session(db, token)
