from __future__ import annotations

import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ValidationError
from app.core.security import hash_password
from app.models.audit import AuditEvent
from app.models.auth import AuthIdentity, OwnerProfile
from app.repositories.audit import AuditEventRepository
from app.repositories.auth import AuthIdentityRepository, OwnerProfileRepository

logger = logging.getLogger("r_matrix.auth.bootstrap")

MIN_PASSWORD_LENGTH = 12


async def bootstrap_owner(
    db_session: AsyncSession,
    display_name: str,
    username: str,
    password: str,
    telegram_chat_id: str,
) -> OwnerProfile:
    """Create the single owner account and its credentials.

    ``telegram_chat_id`` is accepted for the caller's convenience but not
    persisted: no M2 model has a column for it, so OTP delivery reads
    ``TELEGRAM_OWNER_CHAT_ID`` from settings instead.

    The password and its hash are never logged.
    """
    profiles = OwnerProfileRepository()

    if await profiles.get_first(db_session) is not None:
        raise ConflictError("Owner account already exists.")

    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
        )

    identities = AuthIdentityRepository()
    if await identities.get_by_username(db_session, username) is not None:
        raise ConflictError("Username is already taken.")

    profile = OwnerProfile(display_name=display_name)
    db_session.add(profile)
    # Flush (not commit) so the primary key exists for the identity row.
    await db_session.flush()

    identity = AuthIdentity(
        owner_id=profile.id,
        username=username,
        password_hash=hash_password(password),
        is_active=True,
        failed_attempts=0,
    )
    db_session.add(identity)

    try:
        await db_session.commit()
    except IntegrityError as exc:
        await db_session.rollback()
        logger.warning("Owner bootstrap rejected: identity constraint violated")
        raise ConflictError("Username is already taken.") from exc

    await db_session.refresh(profile)

    audit = AuditEvent(
        actor="system",
        action="owner_bootstrapped",
        resource="owner_profile",
        outcome="success",
        detail=f"owner_id={profile.id}",
    )
    try:
        await AuditEventRepository().create(db_session, audit)
        await db_session.commit()
    except Exception:
        # The account exists at this point; a failed audit row must not undo it.
        await db_session.rollback()
        logger.warning("Owner bootstrap: audit event could not be written")

    logger.info("Owner account bootstrapped: id=%s", profile.id)
    return profile
