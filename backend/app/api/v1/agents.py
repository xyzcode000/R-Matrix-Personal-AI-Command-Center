from __future__ import annotations

import json
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import require_auth
from app.core.errors import NotFoundError
from app.core.timezone import to_ist
from app.db import get_db
from app.models.agents import AgentRun
from app.models.auth import Session
from app.repositories.agents import AgentRunRepository
from app.services.agents.orchestrator import AgentOrchestrator
from app.services.agents.registry import list_agents

logger = logging.getLogger("r_matrix.api.agents")

router = APIRouter(prefix="/api/v1/agents", tags=["agents"])

DEFAULT_RUN_LIMIT = 50
MAX_RUN_LIMIT = 200
MAX_STEPS_IN_PAYLOAD = 50


class AgentRunRequest(BaseModel):
    input: dict = Field(default_factory=dict)
    confirm: bool = False


def _utc(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _json_or_none(raw: str | None) -> object:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def agent_run_payload(agent_run: AgentRun, *, include_result: bool = False) -> dict:
    """One run as the owner may see it.

    ``input_data`` is never included: it can hold private content, and only the
    owner-facing result of a completed run is returned.
    """
    payload: dict = {
        "id": agent_run.id,
        "agent_name": agent_run.agent_name,
        "status": agent_run.status,
        "source": agent_run.source,
        "error_message": agent_run.error_message,
        "created_at_utc": _utc(agent_run.created_at),
        "created_at_ist": to_ist(agent_run.created_at),
        "started_at_utc": _utc(agent_run.started_at),
        "started_at_ist": to_ist(agent_run.started_at),
        "finished_at_utc": _utc(agent_run.finished_at),
        "finished_at_ist": to_ist(agent_run.finished_at),
        "cancelled_at_utc": _utc(agent_run.cancelled_at),
        "cancelled_at_ist": to_ist(agent_run.cancelled_at),
    }

    if include_result:
        payload["result"] = _json_or_none(agent_run.result_data)
        steps = _json_or_none(agent_run.steps_log)
        payload["steps"] = (
            steps[:MAX_STEPS_IN_PAYLOAD] if isinstance(steps, list) else steps
        )
    elif agent_run.status == "completed":
        # A completed run owns its result even on the list endpoint.
        payload["result"] = _json_or_none(agent_run.result_data)
    return payload


@router.get("")
async def list_registered_agents(auth: Session = Depends(require_auth)) -> list[dict]:
    """The registered agents: name, description, tools, approval flag."""
    return list_agents()


@router.get("/runs")
async def list_agent_runs(
    agent_name: str | None = None,
    status: str | None = None,
    limit: int = Query(default=DEFAULT_RUN_LIMIT, ge=1, le=MAX_RUN_LIMIT),
    offset: int = Query(default=0, ge=0),
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    rows = await AgentRunRepository().get_by_owner(
        db,
        auth.owner_id,
        agent_name=agent_name,
        status=status,
        limit=limit,
        offset=offset,
    )
    return [agent_run_payload(row) for row in rows]


@router.get("/runs/{run_id}")
async def get_agent_run(
    run_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    agent_run = await AgentRunRepository().get_by_id_and_owner(
        db, run_id, auth.owner_id
    )
    if agent_run is None:
        raise NotFoundError("Agent run not found.")
    return agent_run_payload(agent_run, include_result=True)


@router.post("/runs/{run_id}/cancel")
async def cancel_agent_run(
    run_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    agent_run = await AgentOrchestrator().cancel(db, run_id, auth.owner_id)
    return agent_run_payload(agent_run, include_result=True)


@router.post("/{agent_name}/run")
async def run_agent(
    agent_name: str,
    payload: AgentRunRequest | None = None,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    request = payload or AgentRunRequest()
    agent_run = await AgentOrchestrator().run(
        db,
        auth.owner_id,
        agent_name,
        request.input,
        source="api",
        confirm=request.confirm,
    )
    logger.info(
        "Agent run requested: agent=%s run_id=%s status=%s",
        agent_name,
        agent_run.id,
        agent_run.status,
    )
    return agent_run_payload(agent_run)


__all__ = ["agent_run_payload", "router"]
