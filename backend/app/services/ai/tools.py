from __future__ import annotations

import inspect
import logging
from collections.abc import Callable
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import RMatrixError
from app.core.timezone import is_past, to_ist
from app.models.work import TASK_STATUSES
from app.repositories.memory import MemoryRepository
from app.repositories.work import ProjectRepository, TaskRepository
from app.services.documents.retrieval import search_documents as search_document_chunks
from app.services.research.service import run_research
from app.services.tasks.task_service import TaskService

logger = logging.getLogger("r_matrix.ai.tools")

# name -> {"name", "description", "parameters", "handler"}
TOOL_REGISTRY: dict[str, dict] = {}

MAX_DOCUMENT_RESULTS = 10
MAX_WEB_RESULTS = 5
MAX_TASK_RESULTS = 50
MAX_PROJECT_RESULTS = 50
MAX_MEMORY_RESULTS = 50

NEEDS_CONTEXT_ERROR = (
    "This tool needs an owner context (db_session and owner_id)."
)


def register_tool(
    name: str,
    description: str,
    parameters: dict,
    handler: Callable,
) -> None:
    """Register a tool. Raises ValueError if the name is already taken."""
    if name in TOOL_REGISTRY:
        raise ValueError(f"Tool '{name}' is already registered.")

    TOOL_REGISTRY[name] = {
        "name": name,
        "description": description,
        "parameters": parameters,
        "handler": handler,
    }


def get_tool_schemas() -> list[dict]:
    """Ollama-compatible tool schema list for every registered tool."""
    return [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool["description"],
                "parameters": tool["parameters"],
            },
        }
        for tool in TOOL_REGISTRY.values()
    ]


async def execute_tool(
    name: str,
    arguments: dict | None = None,
    *,
    db_session: AsyncSession | None = None,
    owner_id: int | None = None,
) -> dict:
    """Run a registered tool. Never raises.

    ``db_session`` and ``owner_id`` are injected by the caller (the agent
    orchestrator) and reach only the handlers that declare them; a tool that
    needs a session but was given none returns an error dict instead of
    touching the database.

    Only the tool name and success/failure are logged: arguments and results
    can contain private content.
    """
    tool = TOOL_REGISTRY.get(name)
    if tool is None:
        logger.warning("Tool execution rejected: unknown tool name=%s", name)
        return {"result": None, "error": "Unknown tool."}

    call_arguments = dict(arguments or {})
    if db_session is not None:
        call_arguments.setdefault("db_session", db_session)
    if owner_id is not None:
        call_arguments.setdefault("owner_id", owner_id)

    try:
        result = tool["handler"](**call_arguments)
        if inspect.isawaitable(result):
            result = await result
    except Exception as exc:  # noqa: BLE001 - tools must not break the turn
        logger.warning(
            "Tool execution failed: name=%s error=%s", name, type(exc).__name__
        )
        return {"result": None, "error": "Tool execution failed."}

    logger.info("Tool executed: name=%s", name)
    return {"result": result, "error": None}


# --------------------------------------------------------------------------
# Handlers: each takes the injected db_session/owner_id plus its parameters
# --------------------------------------------------------------------------


def _require_context(db_session: object | None, owner_id: int | None) -> dict | None:
    """The error dict for a tool that cannot run without an owner context."""
    if db_session is None or owner_id is None:
        return {"error": NEEDS_CONTEXT_ERROR}
    return None


def _clamp(value: object, default: int, low: int, high: int) -> int:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(low, min(number, high))


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _task_summary(task) -> dict:  # noqa: ANN001 - a Task row
    return {
        "id": task.id,
        "title": task.title,
        "status": task.status,
        "priority": task.priority,
        "project_id": task.project_id,
        "due_at_utc": _iso(task.due_at_utc),
        "due_at_ist": to_ist(task.due_at_utc),
        "overdue": bool(task.due_at_utc is not None and is_past(task.due_at_utc)),
    }


async def _search_documents_handler(
    db_session: AsyncSession | None = None,
    owner_id: int | None = None,
    query: object = "",
    document_id: object = None,
    limit: object = 5,
) -> dict:
    missing = _require_context(db_session, owner_id)
    if missing is not None:
        return {**missing, "results": []}

    text = str(query or "").strip()
    if not text:
        return {"error": "A query is required.", "results": []}

    rows = await search_document_chunks(
        owner_id,
        text,
        db_session,
        document_id=_optional_int(document_id),
        limit=_clamp(limit, 5, 1, MAX_DOCUMENT_RESULTS),
    )
    return {"query": text, "count": len(rows), "results": rows}


async def _web_search_handler(
    db_session: AsyncSession | None = None,
    owner_id: int | None = None,
    query: object = "",
    max_results: object = 3,
) -> dict:
    missing = _require_context(db_session, owner_id)
    if missing is not None:
        return {**missing, "results": [], "citations": []}

    text = str(query or "").strip()
    if not text:
        return {"error": "A query is required.", "results": [], "citations": []}

    try:
        payload = await run_research(
            owner_id,
            text,
            db_session,
            max_results=_clamp(max_results, 3, 1, MAX_WEB_RESULTS),
        )
    except RMatrixError as exc:
        # Includes the honest "not configured" state: the caller reports it.
        return {"error": exc.message, "results": [], "citations": []}
    except Exception as exc:  # noqa: BLE001 - never raise out of a tool
        logger.warning("web_search tool failed: %s", type(exc).__name__)
        return {"error": "Web search failed.", "results": [], "citations": []}

    return {
        "query": text,
        "count": payload.get("result_count", 0),
        "citations": payload.get("citations", []),
        "results": payload.get("results", []),
    }


async def _create_task_handler(
    db_session: AsyncSession | None = None,
    owner_id: int | None = None,
    title: object = "",
    due_at: object = None,
    priority: object = None,
    project_id: object = None,
) -> dict:
    missing = _require_context(db_session, owner_id)
    if missing is not None:
        return missing

    due_text = str(due_at).strip() if due_at else None
    try:
        task = await TaskService().create(
            db_session,
            owner_id,
            str(title or "").strip(),
            priority=str(priority or "medium").strip().lower(),
            due_at_str=due_text,
            project_id=_optional_int(project_id),
        )
    except RMatrixError as exc:
        return {"error": exc.message}

    return _task_summary(task)


async def _list_tasks_handler(
    db_session: AsyncSession | None = None,
    owner_id: int | None = None,
    status: object = None,
    limit: object = 10,
) -> dict:
    missing = _require_context(db_session, owner_id)
    if missing is not None:
        return {**missing, "tasks": []}

    status_value = str(status or "pending").strip().lower()
    if status_value not in TASK_STATUSES:
        return {
            "error": "status must be one of: " + ", ".join(TASK_STATUSES),
            "tasks": [],
        }

    rows = await TaskRepository().get_by_owner(
        db_session,
        owner_id,
        status=status_value,
        limit=_clamp(limit, 10, 1, MAX_TASK_RESULTS),
    )
    return {
        "status": status_value,
        "count": len(rows),
        "tasks": [_task_summary(row) for row in rows],
    }


async def _complete_task_handler(
    db_session: AsyncSession | None = None,
    owner_id: int | None = None,
    task_id: object = None,
) -> dict:
    missing = _require_context(db_session, owner_id)
    if missing is not None:
        return missing

    identifier = _optional_int(task_id)
    if identifier is None:
        return {"error": "task_id must be an integer."}

    try:
        task = await TaskService().complete(db_session, identifier, owner_id)
    except RMatrixError as exc:
        return {"error": exc.message}

    return {
        **_task_summary(task),
        "completed": True,
        "completed_at_utc": _iso(task.completed_at),
        "completed_at_ist": to_ist(task.completed_at),
    }


async def _list_projects_handler(
    db_session: AsyncSession | None = None,
    owner_id: int | None = None,
    limit: object = 10,
) -> dict:
    missing = _require_context(db_session, owner_id)
    if missing is not None:
        return {**missing, "projects": []}

    rows = await ProjectRepository().get_by_owner(
        db_session,
        owner_id,
        limit=_clamp(limit, 10, 1, MAX_PROJECT_RESULTS),
    )
    return {
        "count": len(rows),
        "projects": [
            {
                "id": row.id,
                "name": row.name,
                "status": row.status,
                "priority": row.priority,
            }
            for row in rows
        ],
    }


async def _recent_memory_handler(
    db_session: AsyncSession | None = None,
    owner_id: int | None = None,
    limit: object = 10,
) -> dict:
    missing = _require_context(db_session, owner_id)
    if missing is not None:
        return {**missing, "items": []}

    # Approved, unexpired items only: the same set the chat prompt may use.
    rows = await MemoryRepository().get_approved(
        db_session,
        owner_id,
        limit=_clamp(limit, 10, 1, MAX_MEMORY_RESULTS),
    )
    return {
        "count": len(rows),
        "items": [
            {
                "id": row.id,
                "content": row.content,
                "category": row.category,
                "confidence": row.confidence,
            }
            for row in rows
        ],
    }


register_tool(
    name="get_current_time",
    description="Returns the current date and time in the owner's timezone.",
    parameters={"type": "object", "properties": {}, "required": []},
    handler=lambda **_: {
        "datetime": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    },
)

register_tool(
    name="search_documents",
    description="Search the owner's uploaded documents and return relevant passages.",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Search query"},
            "document_id": {
                "type": "integer",
                "description": "Optional: search within specific document",
            },
            "limit": {
                "type": "integer",
                "description": "Max results (1-10)",
                "default": 5,
            },
        },
        "required": ["query"],
    },
    handler=_search_documents_handler,
)

register_tool(
    name="web_search",
    description="Search the web for current information.",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Search query"},
            "max_results": {
                "type": "integer",
                "description": "Max results (1-5)",
                "default": 3,
            },
        },
        "required": ["query"],
    },
    handler=_web_search_handler,
)

register_tool(
    name="create_task",
    description="Create a new task with optional due date.",
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "due_at": {
                "type": "string",
                "description": "IST datetime YYYY-MM-DD HH:MM",
            },
            "priority": {
                "type": "string",
                "enum": ["low", "medium", "high", "critical"],
            },
            "project_id": {"type": "integer"},
        },
        "required": ["title"],
    },
    handler=_create_task_handler,
)

register_tool(
    name="list_tasks",
    description="List the owner's pending tasks.",
    parameters={
        "type": "object",
        "properties": {
            "status": {"type": "string", "default": "pending"},
            "limit": {"type": "integer", "default": 10},
        },
        "required": [],
    },
    handler=_list_tasks_handler,
)

register_tool(
    name="complete_task",
    description="Mark a task as completed by its ID.",
    parameters={
        "type": "object",
        "properties": {"task_id": {"type": "integer"}},
        "required": ["task_id"],
    },
    handler=_complete_task_handler,
)

register_tool(
    name="list_projects",
    description="List the owner's active projects.",
    parameters={
        "type": "object",
        "properties": {"limit": {"type": "integer", "default": 10}},
        "required": [],
    },
    handler=_list_projects_handler,
)

register_tool(
    name="recent_memory",
    description="Retrieve recent approved memory items.",
    parameters={
        "type": "object",
        "properties": {"limit": {"type": "integer", "default": 10}},
        "required": [],
    },
    handler=_recent_memory_handler,
)
