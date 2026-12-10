from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone

from passlib.context import CryptContext

logger = logging.getLogger("r_matrix.security")

pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")

# Name of the session cookie. It lives here so the CSRF middleware can read it
# without importing the API layer.
SESSION_COOKIE_NAME = "r_matrix_session"

# Expiry and throttling policy.
OTP_EXPIRY_SECONDS = 300
OTP_MAX_ATTEMPTS = 5
SESSION_EXPIRY_SECONDS = 86400 * 7
MAX_FAILED_LOGIN_ATTEMPTS = 5
LOCKOUT_DURATION_SECONDS = 900


def utcnow_naive() -> datetime:
    """Current UTC time without tzinfo.

    SQLite stores DateTime columns as naive UTC strings, so every expiry
    comparison must stay naive: mixing in an offset-aware value either raises
    TypeError or silently compares against a string.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


def hash_password(password: str) -> str:
    """Hash a password with Argon2. The plain value is never logged."""
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    """Check a password against its hash.

    A corrupt or unparsable hash counts as a failed login rather than a 500.
    """
    if not hashed:
        return False
    try:
        return pwd_context.verify(plain, hashed)
    except (ValueError, TypeError):
        logger.warning("verify_password: stored hash could not be parsed")
        return False


def generate_session_token() -> str:
    """64-character hex session token (32 random bytes)."""
    return secrets.token_hex(32)


def generate_otp_code() -> str:
    """Zero-padded six-digit one-time code."""
    return str(secrets.randbelow(1_000_000)).zfill(6)


def hash_otp(code: str) -> str:
    """Hash an OTP code before it is stored."""
    return pwd_context.hash(code)


def verify_otp(code: str, hashed: str) -> bool:
    """Check an OTP code against its stored hash."""
    if not hashed:
        return False
    try:
        return pwd_context.verify(code, hashed)
    except (ValueError, TypeError):
        logger.warning("verify_otp: stored OTP hash could not be parsed")
        return False
