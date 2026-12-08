from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationError
from app.models.audit import AuditEvent
from app.repositories.audit import AuditEventRepository

logger = logging.getLogger("r_matrix.services.tasks")


def validate_choice(value: str, allowed: tuple[str, ...], field: str) -> str:
    """Normalise a enum-like field and reject anything outside ``allowed``."""
    normalised = (value or "").strip().lower()
    if normalised not in allowed:
        raise ValidationError(
            f"{field} must be one of: " + ", ".join(allowed)
        )
    return normalised


def validate_text(
    value: str | None,
    field: str,
    max_length: int,
    *,
    required: bool = True,
) -> str | None:
    """Strip and length-check a user-supplied string.

    Error messages name the field and its limit but never echo the value.
    """
    if value is None:
        if required:
            raise ValidationError(f"{field} must not be empty.")
        return None

    stripped = value.strip()
    if not stripped:
        if required:
            raise ValidationError(f"{field} must not be empty.")
        return None
    if len(stripped) > max_length:
        raise ValidationError(
            f"{field} must be at most {max_length} characters."
        )
    return stripped


async def write_audit(
    db: AsyncSession,
    owner_id: int,
    action: str,
    resource: str,
    detail: str | None = None,
    *,
    outcome: str = "success",
) -> None:
    """Record an audit event in its own transaction.

    A logging failure must never undo a write the owner already made, so an
    error here is swallowed and only the action name is logged.
    """
    try:
        await AuditEventRepository().create(
            db,
            AuditEvent(
                actor=f"owner:{owner_id}",
                action=action,
                resource=resource,
                outcome=outcome,
                detail=detail,
            ),
        )
        await db.commit()
    except Exception:  # noqa: BLE001 - never fail a completed write
        await db.rollback()
        logger.warning("Audit event could not be written: action=%s", action)
