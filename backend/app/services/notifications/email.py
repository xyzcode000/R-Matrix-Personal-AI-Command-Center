from __future__ import annotations

import asyncio
import functools
import logging
import smtplib
from email.message import EmailMessage

from app.core.config import get_settings

logger = logging.getLogger("r_matrix.notifications.email")

settings = get_settings()

SMTP_SSL_PORT = 465
SMTP_TIMEOUT_SECONDS = 15


def is_smtp_configured() -> bool:
    """True only when host, user and password are all set.

    A half-filled SMTP block is treated as "not configured": better a clear
    DEV ONLY log line than a login attempt that is guaranteed to fail.
    """
    return bool(
        settings.smtp_host.strip()
        and settings.smtp_user.strip()
        and settings.smtp_pass.strip()
    )


def _recipient_domain(address: str) -> str:
    """The part after '@', so logs never contain a full address."""
    _, _, domain = (address or "").rpartition("@")
    return domain or "unknown"


def _single_line(value: str) -> str:
    """Flatten CR/LF so a header cannot be injected through a subject."""
    return " ".join((value or "").split())


def _send_sync(to: str, subject: str, body: str) -> bool:
    """Blocking SMTP send; called from a worker thread only."""
    host = settings.smtp_host.strip()
    port = int(settings.smtp_port or 587)
    sender = settings.smtp_sender.strip() or settings.smtp_user.strip()

    message = EmailMessage()
    message["From"] = sender
    message["To"] = to
    message["Subject"] = _single_line(subject)
    message.set_content(body)

    domain = _recipient_domain(to)
    try:
        if port == SMTP_SSL_PORT:
            client = smtplib.SMTP_SSL(host, port, timeout=SMTP_TIMEOUT_SECONDS)
        else:
            client = smtplib.SMTP(host, port, timeout=SMTP_TIMEOUT_SECONDS)

        with client:
            if port != SMTP_SSL_PORT:
                client.starttls()
            client.login(settings.smtp_user.strip(), settings.smtp_pass)
            client.send_message(message)
    except Exception as exc:  # noqa: BLE001 - delivery is best effort
        # Only the error type and the recipient domain are logged: never the
        # credentials, the address or the body.
        logger.warning(
            "Email delivery failed: domain=%s error=%s",
            domain,
            type(exc).__name__,
        )
        return False

    logger.info("Email delivered: domain=%s", domain)
    return True


async def send_email(
    to: str,
    subject: str,
    body: str,
) -> bool:
    """Send a plain-text email, returning False instead of raising.

    smtplib is blocking, so the connection runs in the default thread executor
    and never stalls the event loop.
    """
    recipient = (to or "").strip()
    if not recipient or not is_smtp_configured():
        return False

    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(
            None, functools.partial(_send_sync, recipient, subject, body)
        )
    except Exception as exc:  # noqa: BLE001 - delivery is best effort
        logger.warning(
            "Email delivery failed: domain=%s error=%s",
            _recipient_domain(recipient),
            type(exc).__name__,
        )
        return False
