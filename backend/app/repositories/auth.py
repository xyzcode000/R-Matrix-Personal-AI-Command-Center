from __future__ import annotations

from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import utcnow_naive
from app.models.auth import AuthIdentity, OTPChallenge, OwnerProfile, Session
from app.repositories.base import BaseRepository


class OwnerProfileRepository(BaseRepository[OwnerProfile]):
    """Access to the single owner profile."""

    def __init__(self) -> None:
        super().__init__(OwnerProfile)

    async def get_first(self, session: AsyncSession) -> OwnerProfile | None:
        statement = (
            select(OwnerProfile).order_by(OwnerProfile.id.asc()).limit(1)
        )
        result = await session.execute(statement)
        return result.scalars().first()


class AuthIdentityRepository(BaseRepository[AuthIdentity]):
    """Access to the owner's credentials."""

    def __init__(self) -> None:
        super().__init__(AuthIdentity)

    async def get_by_username(
        self,
        session: AsyncSession,
        username: str,
    ) -> AuthIdentity | None:
        statement = select(AuthIdentity).where(AuthIdentity.username == username)
        result = await session.execute(statement)
        return result.scalars().first()

    async def get_by_owner_id(
        self,
        session: AsyncSession,
        owner_id: int,
    ) -> AuthIdentity | None:
        statement = select(AuthIdentity).where(AuthIdentity.owner_id == owner_id)
        result = await session.execute(statement)
        return result.scalars().first()

    async def increment_failed_attempts(
        self,
        session: AsyncSession,
        identity: AuthIdentity,
    ) -> None:
        identity.failed_attempts = (identity.failed_attempts or 0) + 1
        await session.flush()

    async def reset_failed_attempts(
        self,
        session: AsyncSession,
        identity: AuthIdentity,
    ) -> None:
        identity.failed_attempts = 0
        await session.flush()

    async def set_locked_until(
        self,
        session: AsyncSession,
        identity: AuthIdentity,
        until: datetime,
    ) -> None:
        identity.locked_until = until
        await session.flush()

    async def record_login(
        self,
        session: AsyncSession,
        identity: AuthIdentity,
    ) -> None:
        identity.last_login_at = utcnow_naive()
        identity.failed_attempts = 0
        # A successful login after a lockout must not leave a stale lock behind.
        identity.locked_until = None
        await session.flush()


class SessionRepository(BaseRepository[Session]):
    """Access to server-side sessions."""

    def __init__(self) -> None:
        super().__init__(Session)

    async def get_by_token(
        self,
        session: AsyncSession,
        token: str,
    ) -> Session | None:
        statement = select(Session).where(Session.session_token == token)
        result = await session.execute(statement)
        return result.scalars().first()

    async def get_active_sessions(
        self,
        session: AsyncSession,
        owner_id: int,
    ) -> list[Session]:
        now = utcnow_naive()
        statement = (
            select(Session)
            .where(
                Session.owner_id == owner_id,
                Session.revoked_at.is_(None),
                Session.expires_at > now,
            )
            .order_by(Session.issued_at.desc(), Session.id.desc())
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def revoke(self, session: AsyncSession, sess_obj: Session) -> None:
        sess_obj.revoked_at = utcnow_naive()
        await session.flush()

    async def revoke_all(self, session: AsyncSession, owner_id: int) -> int:
        now = utcnow_naive()
        statement = (
            update(Session)
            .where(
                Session.owner_id == owner_id,
                Session.revoked_at.is_(None),
                Session.expires_at > now,
            )
            .values(revoked_at=now)
        )
        result = await session.execute(statement)
        await session.flush()
        return int(result.rowcount or 0)


class OTPChallengeRepository(BaseRepository[OTPChallenge]):
    """Access to OTP login challenges."""

    def __init__(self) -> None:
        super().__init__(OTPChallenge)

    async def get_active_for_owner(
        self,
        session: AsyncSession,
        owner_id: int,
    ) -> OTPChallenge | None:
        now = utcnow_naive()
        statement = (
            select(OTPChallenge)
            .where(
                OTPChallenge.owner_id == owner_id,
                OTPChallenge.consumed_at.is_(None),
                OTPChallenge.expires_at > now,
            )
            .order_by(OTPChallenge.id.desc())
            .limit(1)
        )
        result = await session.execute(statement)
        return result.scalars().first()

    async def mark_consumed(
        self,
        session: AsyncSession,
        otp: OTPChallenge,
    ) -> None:
        otp.consumed_at = utcnow_naive()
        await session.flush()

    async def increment_attempts(
        self,
        session: AsyncSession,
        otp: OTPChallenge,
    ) -> None:
        otp.attempts = (otp.attempts or 0) + 1
        await session.flush()
