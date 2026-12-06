from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import require_auth
from app.core.errors import NotFoundError, ValidationError
from app.core.security import utcnow_naive
from app.db import get_db
from app.models.audit import AuditEvent
from app.models.auth import Session
from app.models.memory import MEMORY_CATEGORIES, MemoryItem
from app.repositories.audit import AuditEventRepository
from app.repositories.memory import MemoryRepository

logger = logging.getLogger("r_matrix.api.memory")

router = APIRouter(prefix="/api/v1/memory", tags=["memory"])

MAX_CONTENT_LENGTH = 2000
DEFAULT_PAGE_LIMIT = 50
SEARCH_LIMIT = 20


class MemoryCreateRequest(BaseModel):
    content: str = Field(min_length=1, max_length=MAX_CONTENT_LENGTH)
    category: str
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)

    @field_validator("content")
    @classmethod
    def content_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("content must not be empty")
        return stripped

    @field_validator("category")
    @classmethod
    def category_must_be_known(cls, value: str) -> str:
        normalised = value.strip().lower()
        if normalised not in MEMORY_CATEGORIES:
            raise ValueError(
                "category must be one of: " + ", ".join(MEMORY_CATEGORIES)
            )
        return normalised


class MemoryUpdateRequest(BaseModel):
    content: str | None = Field(default=None, max_length=MAX_CONTENT_LENGTH)
    category: str | None = None

    @field_validator("content")
    @classmethod
    def content_must_not_be_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("content must not be empty")
        return stripped

    @field_validator("category")
    @classmethod
    def category_must_be_known(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalised = value.strip().lower()
        if normalised not in MEMORY_CATEGORIES:
            raise ValueError(
                "category must be one of: " + ", ".join(MEMORY_CATEGORIES)
            )
        return normalised


def _iso(value) -> str | None:
    return f"{value.isoformat()}Z" if value is not None else None


def _item_payload(item: MemoryItem) -> dict:
    return {
        "id": item.id,
        "content": item.content,
        "category": item.category,
        "source_type": item.source_type,
        "source_id": item.source_id,
        "source_detail": item.source_detail,
        "confidence": item.confidence,
        "approval_state": item.approval_state,
        "approved_at": _iso(item.approved_at),
        "expires_at": _iso(item.expires_at),
        "created_at": _iso(item.created_at),
    }


async def _get_or_404(
    db: AsyncSession, item_id: int, owner_id: int
) -> MemoryItem:
    item = await MemoryRepository().get_by_id_and_owner(db, item_id, owner_id)
    if item is None:
        raise NotFoundError("Memory item not found.")
    return item


@router.get("")
async def list_memory(
    category: str | None = None,
    approval_state: str | None = None,
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    rows = await MemoryRepository().get_by_owner(
        db,
        auth.owner_id,
        category=category,
        approval_state=approval_state,
        limit=limit,
        offset=offset,
    )
    return [_item_payload(row) for row in rows]


@router.get("/pending")
async def list_pending(
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    rows = await MemoryRepository().get_pending(db, auth.owner_id)
    return [_item_payload(row) for row in rows]


@router.get("/search")
async def search_memory(
    q: str = Query(min_length=2, max_length=200),
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    rows = await MemoryRepository().search_approved(
        db, auth.owner_id, q, limit=SEARCH_LIMIT
    )
    return [_item_payload(row) for row in rows]


@router.post("")
async def create_memory(
    payload: MemoryCreateRequest,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    item = MemoryItem(
        owner_id=auth.owner_id,
        content=payload.content,
        category=payload.category,
        source_type="manual",
        confidence=payload.confidence,
        approval_state="approved",
        approved_at=utcnow_naive(),
    )
    await MemoryRepository().create(db, item)
    await db.commit()
    return _item_payload(item)


@router.patch("/{item_id}/approve")
async def approve_memory(
    item_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    repository = MemoryRepository()
    item = await _get_or_404(db, item_id, auth.owner_id)

    # Idempotent: approving an already-approved item changes nothing.
    if item.approval_state != "approved":
        await repository.approve(db, item)
        await db.commit()
        await db.refresh(item)
    return _item_payload(item)


@router.patch("/{item_id}/reject")
async def reject_memory(
    item_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    repository = MemoryRepository()
    item = await _get_or_404(db, item_id, auth.owner_id)

    if item.approval_state != "rejected":
        await repository.reject(db, item)
        await db.commit()
        await db.refresh(item)
    return _item_payload(item)


@router.patch("/{item_id}")
async def update_memory(
    item_id: int,
    payload: MemoryUpdateRequest,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    item = await _get_or_404(db, item_id, auth.owner_id)
    if item.approval_state != "approved":
        raise ValidationError("Cannot edit a non-approved memory item.")

    if payload.content is not None:
        item.content = payload.content
    if payload.category is not None:
        item.category = payload.category

    await db.flush()
    await db.commit()
    await db.refresh(item)
    return _item_payload(item)


@router.delete("/{item_id}")
async def delete_memory(
    item_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    repository = MemoryRepository()
    item = await _get_or_404(db, item_id, auth.owner_id)

    await repository.delete(db, item)
    await db.commit()

    # Audit in its own transaction so a logging failure cannot undo the delete.
    try:
        await AuditEventRepository().create(
            db,
            AuditEvent(
                actor=f"owner:{auth.owner_id}",
                action="memory_deleted",
                resource=f"memory:{item_id}",
                outcome="success",
            ),
        )
        await db.commit()
    except Exception:  # noqa: BLE001 - never fail a completed delete
        await db.rollback()
        logger.warning("Audit event could not be written: action=memory_deleted")

    return {"deleted": True}
