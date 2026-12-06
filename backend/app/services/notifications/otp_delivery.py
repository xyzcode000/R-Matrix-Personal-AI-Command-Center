from __future__ import annotations

import logging

import httpx

logger = logging.getLogger("r_matrix.otp_delivery")

TELEGRAM_API = "https://api.telegram.org"


async def send_otp_via_telegram(chat_id: str, otp_code: str, bot_token: str) -> bool:
    """Deliver an OTP through the Telegram Bot API.

    Returns False when Telegram is not configured or delivery fails. The bot
    token and the OTP code are never logged; only the error type is.
    """
    if not bot_token or not chat_id:
        return False

    url = f"{TELEGRAM_API}/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": (
            f"Your R Matrix login code: {otp_code}\n"
            "Valid for 5 minutes. Do not share this code."
        ),
    }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(url, json=payload)
        body = response.json()
    except Exception as exc:  # noqa: BLE001 - delivery is best effort
        logger.warning("Telegram OTP delivery failed: %s", type(exc).__name__)
        return False

    if body.get("ok") is not True:
        logger.warning(
            "Telegram OTP delivery rejected: status=%s", response.status_code
        )
        return False
    return True
