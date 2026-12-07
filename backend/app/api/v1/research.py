from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import require_auth
from app.core.errors import NotFoundError
from app.db import get_db
from app.models.audit import AuditEvent
from app.models.auth import Session
from app.models.research import SEARCH_DEPTHS, ResearchQuery
from app.repositories.audit import AuditEventRepository
from app.repositories.research import (
    ResearchQueryRepository,
    ResearchResultRepository,
)
from app.services.research.provider import (
    MAX_RESULTS_LIMIT,
    NOT_CONFIGURED_MESSAGE,
    ResearchNotConfiguredError,
    ResearchProvider,
    TavilyProvider,
    get_provider,
)
from app.services.research.service import (
    DEFAULT_MAX_RESULTS,
    detail_payload,
    query_payload,
    run_research,
)

logger = logging.getLogger("r_matrix.api.research")

router = APIRouter(prefix="/api/v1/research", tags=["research"])

DEFAULT_PAGE_LIMIT = 50
MAX_QUERY_LENGTH = 500

STATUS_MESSAGES = {
    True: "Configured",
    False: "Not configured — set TAVILY_API_KEY",
}


class ResearchRunRequest(BaseModel):
    query: str = Field(min_length=1, max_length=MAX_QUERY_LENGTH)
    max_results: int = Field(default=DEFAULT_MAX_RESULTS, ge=1, le=MAX_RESULTS_LIMIT)
    search_depth: str = Field(default="basic")
    include_content: bool = False

    @field_validator("query")
    @classmethod
    def query_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("query must not be empty")
        return stripped

    @field_validator("search_depth")
    @classmethod
    def search_depth_must_be_known(cls, value: str) -> str:
        normalised = value.strip().lower()
        if normalised not in SEARCH_DEPTHS:
            raise ValueError(
                "search_depth must be one of: " + ", ".join(SEARCH_DEPTHS)
            )
        return normalised


def _blocked_response() -> JSONResponse:
    """The honest "no key yet" answer: 200, with a body the client can render.

    Not a 503: the server is healthy, research is simply not set up.
    """
    return JSONResponse(
        status_code=200,
        content={
            "success": False,
            "blocked": True,
            "results": [],
            "message": NOT_CONFIGURED_MESSAGE,
        },
    )


def _configured_provider() -> ResearchProvider | None:
    """The provider, or None when no key is set. Resolved before any write."""
    try:
        return get_provider()
    except ResearchNotConfiguredError:
        return None


@router.get("/status")
async def research_status(auth: Session = Depends(require_auth)) -> dict:
    configured = TavilyProvider().is_configured()
    return {
        "configured": configured,
        "provider": TavilyProvider.name,
        "message": STATUS_MESSAGES[configured],
    }


async def _get_or_404(
    db: AsyncSession, query_id: int, owner_id: int
) -> ResearchQuery:
    record = await ResearchQueryRepository().get_by_id_and_owner(
        db, query_id, owner_id
    )
    if record is None:
        raise NotFoundError("Research query not found.")
    return record


@router.post("", response_model=None)
@router.post("/search", response_model=None)
async def start_research(
    payload: ResearchRunRequest,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict | JSONResponse:
    # Resolved before any row is written, so an unconfigured provider leaves
    # no half-finished history behind.
    provider = _configured_provider()
    if provider is None:
        logger.info("Research search blocked: provider not configured")
        return _blocked_response()

    return await run_research(
        auth.owner_id,
        payload.query,
        db,
        max_results=payload.max_results,
        search_depth=payload.search_depth,
        include_content=payload.include_content,
        provider=provider,
    )


@router.get("")
async def list_research(
    status: str | None = None,
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    rows = await ResearchQueryRepository().get_by_owner(
        db, auth.owner_id, status=status, limit=limit, offset=offset
    )
    return [query_payload(row) for row in rows]


@router.get("/{query_id}")
async def get_research(
    query_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    record = await _get_or_404(db, query_id, auth.owner_id)
    results = await ResearchResultRepository().get_by_query(db, record.id)
    return detail_payload(record, results)


@router.delete("/{query_id}")
async def delete_research(
    query_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    record = await _get_or_404(db, query_id, auth.owner_id)

    await ResearchResultRepository().delete_by_query(db, record.id)
    await ResearchQueryRepository().delete(db, record)
    await db.commit()

    try:
        await AuditEventRepository().create(
            db,
            AuditEvent(
                actor=f"owner:{auth.owner_id}",
                action="research_deleted",
                resource=f"research:{query_id}",
                outcome="success",
            ),
        )
        await db.commit()
    except Exception:  # noqa: BLE001 - never fail a completed delete
        await db.rollback()
        logger.warning("Audit event could not be written: action=research_deleted")

    return {"deleted": True}
