from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PKMixin, TimestampMixin


class OwnerProfile(Base, PKMixin, TimestampMixin):
    """The single owner of this command center."""

    __tablename__ = "owner_profiles"

    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    timezone: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="Asia/Kolkata",
    )
    preferences: Mapped[str | None] = mapped_column(Text, nullable=True)


class AuthIdentity(Base, PKMixin, TimestampMixin):
    """Username/password credentials for the owner.

    Only the Argon2 hash is stored; the plain password is never persisted or
    logged. ``locked_until`` is naive UTC, matching what SQLite reads back.
    """

    __tablename__ = "auth_identities"

    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owner_profiles.id"),
        nullable=False,
        unique=True,
    )
    username: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        unique=True,
        index=True,
    )
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    failed_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Session(Base, PKMixin, TimestampMixin):
    """A server-side login session, addressed by an opaque random token."""

    __tablename__ = "sessions"
    __table_args__ = (
        Index("ix_sessions_owner_id_revoked_at", "owner_id", "revoked_at"),
    )

    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owner_profiles.id"),
        nullable=False,
    )
    session_token: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
    )
    issued_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    device_hint: Mapped[str | None] = mapped_column(String(200), nullable=True)


class OTPChallenge(Base, PKMixin, TimestampMixin):
    """A one-time login challenge delivered out of band (Telegram).

    Only the Argon2 hash of the code is stored, never the code itself.
    """

    __tablename__ = "otp_challenges"
    __table_args__ = (
        Index("ix_otp_challenges_owner_id_consumed_at", "owner_id", "consumed_at"),
    )

    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owner_profiles.id"),
        nullable=False,
    )
    destination: Mapped[str] = mapped_column(String(200), nullable=False)
    hashed_code: Mapped[str] = mapped_column(String(200), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivery_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
    )
