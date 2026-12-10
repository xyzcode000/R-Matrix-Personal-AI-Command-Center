from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import require_auth
from app.db import get_db
from app.models.auth import Session
from app.services.system.space import compact_database, storage_report

logger = logging.getLogger("r_matrix.api.system")

router = APIRouter(prefix="/api/v1/system", tags=["system"])


@router.get("/storage")
async def get_storage(
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Disk use for the database, file storage and backups, plus row counts."""
    return await storage_report(db)


@router.post("/compact")
async def compact_storage(auth: Session = Depends(require_auth)) -> dict:
    """Run an offline VACUUM and report the bytes before and after.

    Deleted rows leave free pages behind; this returns them to the disk.
    """
    result = await compact_database()
    logger.info(
        "Compact requested: owner=%s reclaimed_bytes=%s",
        auth.owner_id,
        result["reclaimed_bytes"],
    )
    return result
