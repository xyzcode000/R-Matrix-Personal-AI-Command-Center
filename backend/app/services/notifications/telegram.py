from __future__ import annotations

import logging

import httpx

from app.core.config import get_settings

logger = logging.getLogger("r_matrix.telegram")

settings = get_settings()


async def send_otp_via_telegram(destination: str, code: str) -> bool:
    """Deliver an OTP over the Telegram Bot API.

    Returns False when Telegram is not configured or the send fails. The bot
    token and the code itself are never logged.
    """
    token = settings.telegram_bot_token
    if not token or not destination:
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": destination,
        "text": f"R Matrix login code: {code}\nExpires in 5 minutes.",
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(url, json=payload)
    except httpx.HTTPError as exc:
        logger.warning("Telegram OTP delivery failed: %s", exc.__class__.__name__)
        return False

    if response.status_code != 200:
        logger.warning(
            "Telegram OTP delivery rejected: status=%s", response.status_code
        )
        return False
    return True
