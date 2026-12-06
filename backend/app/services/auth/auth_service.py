from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AuthenticationError, ServiceUnavailableError
from app.core.security import (
    LOCKOUT_DURATION_SECONDS,
    MAX_FAILED_LOGIN_ATTEMPTS,
    OTP_EXPIRY_SECONDS,
    OTP_MAX_ATTEMPTS,
    SESSION_EXPIRY_SECONDS,
    generate_otp_code,
    generate_session_token,
    hash_otp,
    utcnow_naive,
    verify_otp,
    verify_password,
)
from app.models.audit import AuditEvent
from app.models.auth import OTPChallenge, Session
from app.repositories.audit import AuditEventRepository
from app.repositories.auth import (
    AuthIdentityRepository,
    OTPChallengeRepository,
    SessionRepository,
)
from app.services.notifications.otp_delivery import send_otp_via_telegram

logger = logging.getLogger("r_matrix.auth")

settings = get_settings()

# Every rejected credential check is padded to at least this long, so an
# attacker cannot tell an unknown username from a wrong password by timing.
MIN_CREDENTIAL_CHECK_SECONDS = 0.1


class AuthService:
    """Two-step, OTP-backed login for the single owner."""

    def __init__(self) -> None:
        self.identities = AuthIdentityRepository()
        self.sessions = SessionRepository()
        self.otps = OTPChallengeRepository()
        self.audit = AuditEventRepository()

    async def _record(
        self,
        db: AsyncSession,
        action: str,
        outcome: str,
        *,
        actor: str = "owner",
        resource: str | None = None,
        detail: str | None = None,
    ) -> None:
        """Commit an audit event immediately.

        Rejections raise right after this call, and the request session rolls
        back on exceptions, so the event has to be durable first. A failed
        audit write never masks the caller's error.
        """
        try:
            await self.audit.create(
                db,
                AuditEvent(
                    actor=actor,
                    action=action,
                    resource=resource,
                    outcome=outcome,
                    detail=detail,
                ),
            )
            await db.commit()
        except Exception:
            await db.rollback()
            logger.warning(
                "Audit event could not be written: action=%s outcome=%s",
                action,
                outcome,
            )

    async def _pad_credential_check(self, started: float) -> None:
        """Sleep out the remainder of the minimum credential-check duration."""
        remaining = MIN_CREDENTIAL_CHECK_SECONDS - (time.perf_counter() - started)
        if remaining > 0:
            await asyncio.sleep(remaining)

    async def login_step1(
        self,
        db: AsyncSession,
        username: str,
        password: str,
        device_hint: str | None = None,
    ) -> dict:
        """Verify credentials, then issue an OTP challenge."""
        started = time.perf_counter()
        identity = await self.identities.get_by_username(db, username)
        if identity is None:
            # Equalise response time so usernames cannot be enumerated.
            await self._pad_credential_check(started)
            await self._record(
                db,
                "login_step1_rejected",
                "failure",
                actor="anonymous",
                detail="unknown_username",
            )
            raise AuthenticationError("Invalid credentials.")

        if not identity.is_active:
            await self._record(
                db,
                "login_step1_rejected",
                "failure",
                actor=identity.username,
                detail="inactive_identity",
            )
            raise AuthenticationError("Invalid credentials.")

        if identity.locked_until is not None and identity.locked_until > utcnow_naive():
            await self._record(
                db,
                "login_step1_rejected",
                "failure",
                actor=identity.username,
                detail="account_locked",
            )
            raise AuthenticationError("Account temporarily locked. Try again later.")

        if not verify_password(password, identity.password_hash):
            await self.identities.increment_failed_attempts(db, identity)
            await db.commit()
            if identity.failed_attempts >= MAX_FAILED_LOGIN_ATTEMPTS:
                await self.identities.set_locked_until(
                    db,
                    identity,
                    utcnow_naive() + timedelta(seconds=LOCKOUT_DURATION_SECONDS),
                )
                await db.commit()
                await self._pad_credential_check(started)
                await self._record(
                    db,
                    "login_step1_rejected",
                    "failure",
                    actor=identity.username,
                    detail="account_locked_after_failed_attempts",
                )
            else:
                await self._pad_credential_check(started)
                await self._record(
                    db,
                    "login_step1_rejected",
                    "failure",
                    actor=identity.username,
                    detail="invalid_password",
                )
            raise AuthenticationError("Invalid credentials.")

        chat_id = settings.telegram_owner_chat_id
        telegram_configured = bool(settings.telegram_bot_token and chat_id)

        if not telegram_configured and settings.app_env == "production":
            await self._record(
                db,
                "login_step1_rejected",
                "failure",
                actor=identity.username,
                detail="otp_delivery_not_configured",
            )
            raise ServiceUnavailableError(
                "OTP delivery not configured. Cannot complete login."
            )

        otp_code = generate_otp_code()
        challenge = OTPChallenge(
            owner_id=identity.owner_id,
            destination=chat_id or "dev-log",
            hashed_code=hash_otp(otp_code),
            expires_at=utcnow_naive() + timedelta(seconds=OTP_EXPIRY_SECONDS),
            attempts=0,
            delivery_status="pending",
        )
        await self.otps.create(db, challenge)
        await db.commit()

        delivered = False
        if telegram_configured:
            delivered = await send_otp_via_telegram(
                chat_id,
                otp_code,
                settings.telegram_bot_token,
            )

        if delivered:
            challenge.delivery_status = "sent"
        elif telegram_configured:
            challenge.delivery_status = "failed"
        else:
            # Development fallback: no Telegram credentials to deliver with.
            logger.info("[DEV ONLY] OTP for challenge %s: %s", challenge.id, otp_code)
            challenge.delivery_status = "dev_logged"
        await db.commit()

        if telegram_configured and not delivered:
            await self._record(
                db,
                "login_step1_otp_failed",
                "failure",
                actor=identity.username,
                detail="otp_delivery_failed",
            )
            raise ServiceUnavailableError("OTP delivery failed. Cannot complete login.")

        await self._record(
            db,
            "login_step1_otp_sent",
            "success",
            actor=identity.username,
            resource=f"otp_challenge:{challenge.id}",
        )
        return {"otp_required": True, "challenge_id": challenge.id}

    async def login_step2(
        self,
        db: AsyncSession,
        challenge_id: int,
        otp_code: str,
        device_hint: str | None = None,
    ) -> dict:
        """Verify the OTP and issue a session token."""
        challenge = await self.otps.get_by_id(db, challenge_id)
        if challenge is None or challenge.consumed_at is not None:
            raise AuthenticationError("Invalid or expired OTP.")

        if challenge.expires_at < utcnow_naive():
            await self._record(
                db,
                "login_step2_rejected",
                "failure",
                actor="anonymous",
                resource=f"otp_challenge:{challenge.id}",
                detail="otp_expired",
            )
            raise AuthenticationError("OTP has expired.")

        await self.otps.increment_attempts(db, challenge)
        await db.commit()

        if challenge.attempts > OTP_MAX_ATTEMPTS:
            await self._record(
                db,
                "login_step2_rejected",
                "failure",
                actor="anonymous",
                resource=f"otp_challenge:{challenge.id}",
                detail="otp_attempts_exceeded",
            )
            raise AuthenticationError("Too many OTP attempts.")

        if not verify_otp(otp_code, challenge.hashed_code):
            await self._record(
                db,
                "login_step2_rejected",
                "failure",
                actor="anonymous",
                resource=f"otp_challenge:{challenge.id}",
                detail="invalid_otp",
            )
            raise AuthenticationError("Invalid OTP code.")

        await self.otps.mark_consumed(db, challenge)
        session_token = generate_session_token()
        issued_at = utcnow_naive()
        expires_at = issued_at + timedelta(seconds=SESSION_EXPIRY_SECONDS)

        await self.sessions.create(
            db,
            Session(
                owner_id=challenge.owner_id,
                session_token=session_token,
                issued_at=issued_at,
                expires_at=expires_at,
                device_hint=device_hint,
            ),
        )
        await db.commit()

        identity = await self.identities.get_by_owner_id(db, challenge.owner_id)
        if identity is not None:
            await self.identities.record_login(db, identity)
            await db.commit()

        await self._record(
            db,
            "login_success",
            "success",
            actor=identity.username if identity is not None else "owner",
            resource="session",
            detail=f"owner_id={challenge.owner_id}",
        )
        return {
            "session_token": session_token,
            "expires_at": expires_at.isoformat() + "Z",
        }

    async def logout(self, db: AsyncSession, session_token: str) -> None:
        """Revoke a session if it exists. Idempotent."""
        session_obj = await self.sessions.get_by_token(db, session_token)
        if session_obj is not None and session_obj.revoked_at is None:
            await self.sessions.revoke(db, session_obj)
            await db.commit()

        await self._record(
            db,
            "logout",
            "success",
            resource="session",
        )

    async def get_current_session(
        self,
        db: AsyncSession,
        session_token: str,
    ) -> Session:
        """Return a live session or raise AuthenticationError."""
        session_obj = await self.sessions.get_by_token(db, session_token)
        if session_obj is None:
            raise AuthenticationError("Session not found.")
        if session_obj.revoked_at is not None:
            raise AuthenticationError("Session has been revoked.")
        if session_obj.expires_at < utcnow_naive():
            raise AuthenticationError("Session has expired.")
        return session_obj
