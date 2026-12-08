"""Multi-step agent orchestration.

One run is one row in ``agent_runs``: it is written before the handler starts,
updated as the run moves, and finished with a result, a failure or a
cancellation. Only the agent name, the run id, the status and the duration are
logged — never the input or the result content.
"""

from __future__ import annotations

import json
import logging
import time

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, ValidationError
from app.core.timezone import utcnow_naive
from app.models.agents import (
    AGENT_RUN_SOURCES,
    CANCELLABLE_AGENT_RUN_STATUSES,
    AgentRun,
)
from app.repositories.agents import AgentRunRepository
from app.services.agents import registry as registry_module
from app.services.ai.tools import execute_tool
from app.services.tasks.common import write_audit

logger = logging.getLogger("r_matrix.agents.orchestrator")

ERROR_MESSAGE_MAX_CHARS = 500
STEPS_LOG_MAX_STEPS = 50
# Keys the orchestrator injects; an input may never overwrite them.
RESERVED_INPUT_KEYS = ("db_session", "owner_id", "run_id", "tool_caller")

APPROVAL_STEP = {
    "step": 0,
    "tool": None,
    "status": "awaiting_approval",
}


def _json(value: object) -> str:
    return json.dumps(value, default=str)


def _input_excerpt(input_data: dict) -> dict:
    """The input minus anything the orchestrator injects itself."""
    return {
        key: value
        for key, value in (input_data or {}).items()
        if key not in RESERVED_INPUT_KEYS
    }


class AgentOrchestrator:
    """Runs registered agents and keeps their durable record honest."""

    def __init__(self) -> None:
        self.runs = AgentRunRepository()

    async def run(
        self,
        db_session: AsyncSession,
        owner_id: int,
        agent_name: str,
        input_data: dict | None,
        source: str = "api",
        confirm: bool = False,
    ) -> AgentRun:
        """Execute one agent workflow and return its ``AgentRun``.

        An agent that requires approval stops at ``awaiting_approval`` before
        its handler runs any tool: nothing consequential happens until the run
        is re-invoked with ``confirm=True``.
        """
        agent = registry_module.get_agent(agent_name)
        if agent is None:
            raise NotFoundError(f"Agent '{agent_name}' not found.")

        payload = _input_excerpt(input_data or {})
        run_source = source if source in AGENT_RUN_SOURCES else "api"
        started = time.perf_counter()

        agent_run = AgentRun(
            owner_id=owner_id,
            agent_name=agent_name,
            status="queued",
            input_data=_json(payload),
            source=run_source,
        )
        await self.runs.create(db_session, agent_run)
        await db_session.commit()
        await db_session.refresh(agent_run)
        run_id = agent_run.id

        agent_run.status = "running"
        agent_run.started_at = utcnow_naive()
        await db_session.commit()

        approved = bool(confirm) or bool(payload.get("confirm"))
        if agent["requires_approval"] and not approved:
            agent_run.status = "awaiting_approval"
            agent_run.steps_log = _json([APPROVAL_STEP])
            await db_session.commit()
            await db_session.refresh(agent_run)
            logger.info(
                "Agent run awaiting approval: agent=%s run_id=%s status=%s",
                agent_name,
                run_id,
                agent_run.status,
            )
            return agent_run

        allowed_tools = set(agent["allowed_tools"])

        async def tool_caller(
            tool_name: str, arguments: dict | None = None
        ) -> dict:
            """Call a tool only if this agent is allowed to use it."""
            if tool_name not in allowed_tools:
                logger.warning(
                    "Agent tool call refused: agent=%s run_id=%s tool=%s",
                    agent_name,
                    run_id,
                    tool_name,
                )
                return {
                    "result": None,
                    "error": "Tool not permitted for this agent.",
                }
            return await execute_tool(
                tool_name,
                arguments or {},
                db_session=db_session,
                owner_id=owner_id,
            )

        try:
            outcome = await agent["handler"](
                db_session=db_session,
                owner_id=owner_id,
                run_id=run_id,
                tool_caller=tool_caller,
                **payload,
            )
        except Exception as exc:  # noqa: BLE001 - a failed run is a recorded run
            return await self._fail(db_session, run_id, exc, started)

        duration_ms = int((time.perf_counter() - started) * 1000)
        steps = outcome.get("steps") if isinstance(outcome, dict) else None
        result = outcome.get("result") if isinstance(outcome, dict) else None
        success = bool(outcome.get("success")) if isinstance(outcome, dict) else False

        if not success:
            return await self._fail(
                db_session,
                run_id,
                RuntimeError(
                    _failure_reason(result) or "The agent could not complete the run."
                ),
                started,
            )

        agent_run.result_data = _json(result)
        agent_run.steps_log = _json(list(steps or [])[:STEPS_LOG_MAX_STEPS])
        agent_run.status = "completed"
        agent_run.error_message = None
        agent_run.finished_at = utcnow_naive()
        await db_session.commit()
        await db_session.refresh(agent_run)

        await write_audit(
            db_session,
            owner_id,
            "agent_completed",
            f"agent_run:{run_id}",
            detail=f"agent={agent_name}",
            outcome="success",
        )
        logger.info(
            "Agent run finished: agent=%s run_id=%s status=%s duration_ms=%s",
            agent_name,
            run_id,
            agent_run.status,
            duration_ms,
        )
        return agent_run

    async def cancel(
        self,
        db_session: AsyncSession,
        run_id: int,
        owner_id: int,
    ) -> AgentRun:
        """Cancel a run that has not finished."""
        agent_run = await self.runs.get_by_id_and_owner(db_session, run_id, owner_id)
        if agent_run is None:
            raise NotFoundError("Agent run not found.")
        if agent_run.status not in CANCELLABLE_AGENT_RUN_STATUSES:
            raise ValidationError("Cannot cancel a finished run.")

        agent_run.status = "cancelled"
        agent_run.cancelled_at = utcnow_naive()
        agent_run.finished_at = utcnow_naive()
        await db_session.commit()
        await db_session.refresh(agent_run)

        await write_audit(
            db_session,
            owner_id,
            "agent_cancelled",
            f"agent_run:{run_id}",
            detail=f"agent={agent_run.agent_name}",
            outcome="success",
        )
        logger.info(
            "Agent run cancelled: agent=%s run_id=%s status=%s",
            agent_run.agent_name,
            run_id,
            agent_run.status,
        )
        return agent_run

    async def _fail(
        self,
        db_session: AsyncSession,
        run_id: int,
        exc: Exception,
        started: float,
    ) -> AgentRun:
        """Record a failed run, even when the handler left the session dirty."""
        duration_ms = int((time.perf_counter() - started) * 1000)
        await db_session.rollback()

        agent_run = await self.runs.get_by_id(db_session, run_id)
        if agent_run is None:  # pragma: no cover - the row was just created
            raise RuntimeError("Agent run disappeared while it was failing.")

        agent_run.status = "failed"
        agent_run.error_message = (
            str(exc) or exc.__class__.__name__
        )[:ERROR_MESSAGE_MAX_CHARS] or None
        agent_run.finished_at = utcnow_naive()
        await db_session.commit()
        await db_session.refresh(agent_run)

        await write_audit(
            db_session,
            agent_run.owner_id,
            "agent_failed",
            f"agent_run:{run_id}",
            detail=f"agent={agent_run.agent_name} error={type(exc).__name__}",
            outcome="failure",
        )
        logger.warning(
            "Agent run failed: agent=%s run_id=%s status=%s duration_ms=%s error=%s",
            agent_run.agent_name,
            run_id,
            agent_run.status,
            duration_ms,
            type(exc).__name__,
        )
        return agent_run


def _failure_reason(result: object) -> str | None:
    """A short, already-safe reason from an unsuccessful handler result."""
    if isinstance(result, dict):
        error = result.get("error")
        if isinstance(error, str) and error.strip():
            return error.strip()[:ERROR_MESSAGE_MAX_CHARS]
    return None
