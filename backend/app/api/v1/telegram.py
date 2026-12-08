from __future__ import annotations

import hmac
import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db import get_db
from app.services.remote.telegram_handler import TelegramCommandHandler

logger = logging.getLogger("r_matrix.api.telegram")

settings = get_settings()

router = APIRouter(prefix="/api/v1/telegram", tags=["telegram"])

SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"


def _rejected() -> JSONResponse:
    return JSONResponse(status_code=403, content={"ok": False})


@router.post("/webhook")
async def telegram_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Receive a Telegram update.

    Telegram does not sign its webhooks, so the shared secret header is the
    only thing separating the bot from anyone who finds this URL: with no
    secret configured the route refuses every request instead of trusting
    them. Telegram retries on a non-200, so a handling problem is still
    answered with 200 after being recorded.
    """
    expected = (settings.telegram_webhook_secret or "").strip()
    provided = (request.headers.get(SECRET_HEADER) or "").strip()
    if not expected or not provided or not hmac.compare_digest(provided, expected):
        logger.warning(
            "Telegram webhook rejected: secret %s",
            "not configured" if not expected else "header mismatch",
        )
        return _rejected()

    try:
        update = await request.json()
    except Exception:  # noqa: BLE001 - a bad body is still acknowledged
        logger.warning("Telegram webhook: unreadable body")
        return JSONResponse(status_code=200, content={"ok": True})

    if not isinstance(update, dict):
        return JSONResponse(status_code=200, content={"ok": True})

    handler = TelegramCommandHandler()
    try:
        reply = await handler.handle_update(update, db)
        if reply:
            message = update.get("message")
            chat = message.get("chat") if isinstance(message, dict) else None
            chat_id = str(chat.get("id")) if isinstance(chat, dict) else ""
            if chat_id:
                await handler._send_response(chat_id, reply)  # noqa: SLF001
    except Exception as exc:  # noqa: BLE001 - Telegram must always get 200
        logger.warning("Telegram webhook handling failed: %s", type(exc).__name__)

    return JSONResponse(status_code=200, content={"ok": True})
