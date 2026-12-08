"""Agent registry: the named workflows an owner may run.

An agent is a fixed definition, not a prompt: it declares the input it
accepts, the tools it may call, whether it needs the owner's approval, and the
async handler that does the work. Registration validates every allowed tool
against ``TOOL_REGISTRY`` so an agent can never reference a tool that does not
exist, and the orchestrator refuses any tool call outside that list at runtime.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.core.timezone import IST_OFFSET, utcnow_naive
from app.services.ai.tools import TOOL_REGISTRY

logger = logging.getLogger("r_matrix.agents.registry")

# name -> {"name", "description", "input_schema", "allowed_tools",
#          "requires_approval", "handler"}
AGENT_REGISTRY: dict[str, dict] = {}

AgentHandler = Callable[..., Awaitable[dict]]

SUMMARY_TASK_LINES = 5


def _tool_outcome(outcome: object) -> tuple[dict, str | None]:
    """Split an ``execute_tool`` result into (payload, error message)."""
    if not isinstance(outcome, dict):
        return {}, "Tool call failed."
    payload = outcome.get("result")
    error = outcome.get("error")
    return (
        payload if isinstance(payload, dict) else {},
        str(error) if error else None,
    )


def _step(number: int, tool: str, error: str | None) -> dict:
    """One step record: which tool ran and whether it succeeded.

    No content is stored here, only the tool name and the outcome.
    """
    return {
        "step": number,
        "tool": tool,
        "status": "ok" if error is None else "error",
    }


def register_agent(
    name: str,
    description: str,
    input_schema: dict,
    allowed_tools: list[str],
    handler: AgentHandler,
    requires_approval: bool = False,
) -> None:
    """Register an agent workflow.

    Raises ValueError if the name is already registered, if a declared tool is
    not in ``TOOL_REGISTRY``, or if the handler is not callable.

    ``allowed_tools`` is the complete set of tools the agent may call: the
    orchestrator hands the handler a caller that refuses anything else.

    ``requires_approval`` pauses the run before the handler executes anything:
    the run stops at ``awaiting_approval`` until it is re-invoked with
    ``confirm=True``.
    """
    if name in AGENT_REGISTRY:
        raise ValueError(f"Agent '{name}' is already registered.")
    if not callable(handler):
        raise ValueError(f"Agent '{name}' handler must be callable.")

    unknown = [tool for tool in allowed_tools if tool not in TOOL_REGISTRY]
    if unknown:
        raise ValueError(
            f"Agent '{name}' declares unknown tool(s): " + ", ".join(sorted(unknown))
        )

    AGENT_REGISTRY[name] = {
        "name": name,
        "description": description,
        "input_schema": input_schema,
        "allowed_tools": list(allowed_tools),
        "requires_approval": bool(requires_approval),
        "handler": handler,
    }


def get_agent(name: str) -> dict | None:
    """Returns the agent definition or None if not registered."""
    return AGENT_REGISTRY.get(name)


def list_agents() -> list[dict]:
    """Every registered agent, without its handler.

    The handler is deliberately absent: it is an internal callable and has no
    place in an API response.
    """
    return [
        {
            "name": agent["name"],
            "description": agent["description"],
            "allowed_tools": list(agent["allowed_tools"]),
            "requires_approval": agent["requires_approval"],
        }
        for agent in AGENT_REGISTRY.values()
    ]


# --------------------------------------------------------------------------
# Handlers. Each one receives the injected owner context plus its input, and
# reaches the rest of the system only through its permitted tools. No agent
# calls the language model directly.
# --------------------------------------------------------------------------


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _clamp(value: object, default: int, low: int, high: int) -> int:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(low, min(number, high))


async def _document_intelligence_handler(
    db_session: Any = None,
    owner_id: int | None = None,
    run_id: int | None = None,
    tool_caller: Callable[..., Awaitable[dict]] | None = None,
    **input_data: object,
) -> dict:
    """Answer from the owner's own documents, with page-level citations."""
    query = str(input_data.get("query") or "").strip()
    if not query:
        return {
            "success": False,
            "result": {
                "answer": "A query is required.",
                "citations": [],
                "match_count": 0,
            },
            "steps": [],
        }

    arguments: dict[str, object] = {
        "query": query,
        "limit": _clamp(input_data.get("limit"), 5, 1, 10),
    }
    document_id = _optional_int(input_data.get("document_id"))
    if document_id is not None:
        arguments["document_id"] = document_id

    outcome = await tool_caller("search_documents", arguments)  # type: ignore[misc]
    payload, error = _tool_outcome(outcome)
    steps = [_step(1, "search_documents", error)]
    if error is not None:
        return {
            "success": False,
            "result": {"error": error, "citations": [], "match_count": 0},
            "steps": steps,
        }

    passages = payload.get("results") or []
    citations = [
        f"[{index}] {passage.get('document_name')}, page {passage.get('page_number')}"
        for index, passage in enumerate(passages, start=1)
    ]
    answer = (
        "\n\n".join(
            f"[{passage.get('document_name')}, page {passage.get('page_number')}]\n"
            f"{passage.get('content')}"
            for passage in passages
        )
        or "No matching passages were found in your documents."
    )

    return {
        "success": True,
        "result": {
            "query": query,
            "answer": answer,
            "citations": citations,
            "match_count": len(passages),
        },
        "steps": steps,
    }


async def _web_intelligence_handler(
    db_session: Any = None,
    owner_id: int | None = None,
    run_id: int | None = None,
    tool_caller: Callable[..., Awaitable[dict]] | None = None,
    **input_data: object,
) -> dict:
    """Summarise current web information, keeping every source."""
    query = str(input_data.get("query") or "").strip()
    if not query:
        return {
            "success": False,
            "result": {"answer": "A query is required.", "sources": []},
            "steps": [],
        }

    outcome = await tool_caller(  # type: ignore[misc]
        "web_search",
        {"query": query, "max_results": _clamp(input_data.get("max_results"), 3, 1, 5)},
    )
    payload, error = _tool_outcome(outcome)
    steps = [_step(1, "web_search", error)]
    if error is not None:
        return {
            "success": False,
            "result": {"error": error, "sources": [], "answer": ""},
            "steps": steps,
        }

    results = payload.get("results") or []
    sources = [result.get("citation") or result.get("url") for result in results]
    answer = (
        "\n\n".join(
            f"{result.get('citation') or result.get('url')}\n"
            f"{result.get('snippet') or result.get('title') or ''}"
            for result in results
        )
        or "No results were returned for that query."
    )

    return {
        "success": True,
        "result": {
            "query": query,
            "answer": answer,
            "sources": sources,
            "result_count": len(results),
        },
        "steps": steps,
    }


async def _task_manager_handler(
    db_session: Any = None,
    owner_id: int | None = None,
    run_id: int | None = None,
    tool_caller: Callable[..., Awaitable[dict]] | None = None,
    **input_data: object,
) -> dict:
    """Create, list or complete one task, one tool call per run."""
    action = str(input_data.get("action") or "").strip().lower()
    if not action:
        if _optional_int(input_data.get("task_id")) is not None:
            action = "complete_task"
        elif str(input_data.get("title") or "").strip():
            action = "create_task"
        else:
            action = "list_tasks"

    if action == "create_task":
        arguments: dict[str, object] = {
            "title": input_data.get("title"),
            "priority": input_data.get("priority") or "medium",
        }
        if input_data.get("due_at"):
            arguments["due_at"] = input_data.get("due_at")
        project_id = _optional_int(input_data.get("project_id"))
        if project_id is not None:
            arguments["project_id"] = project_id
    elif action == "complete_task":
        arguments = {"task_id": _optional_int(input_data.get("task_id"))}
    elif action == "list_tasks":
        arguments = {
            "status": input_data.get("status") or "pending",
            "limit": _clamp(input_data.get("limit"), 10, 1, 50),
        }
    else:
        return {
            "success": False,
            "result": {
                "error": (
                    "Unsupported action. Use create_task, list_tasks or "
                    "complete_task."
                )
            },
            "steps": [],
        }

    outcome = await tool_caller(action, arguments)  # type: ignore[misc]
    payload, error = _tool_outcome(outcome)
    steps = [_step(1, action, error)]
    if error is not None:
        return {"success": False, "result": {"error": error}, "steps": steps}

    return {
        "success": True,
        "result": {"action": action, **payload},
        "steps": steps,
    }


async def _daily_summary_handler(
    db_session: Any = None,
    owner_id: int | None = None,
    run_id: int | None = None,
    tool_caller: Callable[..., Awaitable[dict]] | None = None,
    **input_data: object,
) -> dict:
    """Summarise the owner's day from tasks, projects and recent memory."""
    steps: list[dict] = []

    tasks_outcome = await tool_caller(  # type: ignore[misc]
        "list_tasks", {"status": "pending", "limit": 10}
    )
    tasks_payload, tasks_error = _tool_outcome(tasks_outcome)
    steps.append(_step(1, "list_tasks", tasks_error))

    projects_outcome = await tool_caller("list_projects", {"limit": 10})  # type: ignore[misc]
    projects_payload, projects_error = _tool_outcome(projects_outcome)
    steps.append(_step(2, "list_projects", projects_error))

    memory_outcome = await tool_caller("recent_memory", {"limit": 5})  # type: ignore[misc]
    memory_payload, memory_error = _tool_outcome(memory_outcome)
    steps.append(_step(3, "recent_memory", memory_error))

    if tasks_error is not None:
        return {
            "success": False,
            "result": {"error": tasks_error},
            "steps": steps,
        }

    tasks = tasks_payload.get("tasks") or []
    projects = projects_payload.get("projects") or []
    memory_items = memory_payload.get("items") or []

    ist_now = utcnow_naive() + IST_OFFSET
    overdue = [task for task in tasks if task.get("overdue")]
    lines = [f"Daily summary — {ist_now.strftime('%Y-%m-%d')} (IST)", ""]
    lines.append(f"Pending tasks: {len(tasks)}")
    lines.append(f"Active projects: {len(projects)}")
    lines.append(f"Overdue: {len(overdue)}")
    lines.append(f"Recent approved memory items: {len(memory_items)}")

    if projects:
        lines.append("")
        lines.append("Projects:")
        lines.extend(
            f"- {project.get('name')} — {project.get('status')} / "
            f"{project.get('priority')}"
            for project in projects[:SUMMARY_TASK_LINES]
        )

    if tasks:
        lines.append("")
        lines.append("Next up:")
        for task in tasks[:SUMMARY_TASK_LINES]:
            due = task.get("due_at_ist") or "no due date"
            flag = " (overdue)" if task.get("overdue") else ""
            lines.append(f"- #{task.get('id')} {task.get('title')} — {due}{flag}")

    return {
        "success": True,
        "result": {
            "summary": "\n".join(lines),
            "counts": {
                "pending_tasks": len(tasks),
                "active_projects": len(projects),
                "overdue_tasks": len(overdue),
                "memory_items": len(memory_items),
            },
            "tasks": tasks,
        },
        "steps": steps,
    }


# --------------------------------------------------------------------------
# Registrations (module load time)
# --------------------------------------------------------------------------


register_agent(
    name="document_intelligence",
    description="Search and answer questions from uploaded documents.",
    input_schema={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "What to look for"},
            "document_id": {"type": "integer", "description": "Optional document"},
            "limit": {"type": "integer", "default": 5},
        },
        "required": ["query"],
    },
    allowed_tools=["search_documents"],
    handler=_document_intelligence_handler,
    requires_approval=False,
)

register_agent(
    name="web_intelligence",
    description="Research current information from the web.",
    input_schema={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "What to research"},
            "max_results": {"type": "integer", "default": 3},
        },
        "required": ["query"],
    },
    allowed_tools=["web_search"],
    handler=_web_intelligence_handler,
    requires_approval=False,
)

register_agent(
    name="task_manager",
    description="Create, list and update tasks.",
    input_schema={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["create_task", "list_tasks", "complete_task"],
            },
            "title": {"type": "string"},
            "due_at": {"type": "string", "description": "IST YYYY-MM-DD HH:MM"},
            "priority": {
                "type": "string",
                "enum": ["low", "medium", "high", "critical"],
            },
            "project_id": {"type": "integer"},
            "task_id": {"type": "integer"},
            "status": {"type": "string"},
            "limit": {"type": "integer", "default": 10},
        },
        "required": [],
    },
    allowed_tools=["create_task", "list_tasks", "complete_task"],
    handler=_task_manager_handler,
    requires_approval=True,
)

register_agent(
    name="daily_summary",
    description="Summarise today's tasks, projects and recent activity.",
    input_schema={"type": "object", "properties": {}, "required": []},
    allowed_tools=["list_tasks", "list_projects", "recent_memory"],
    handler=_daily_summary_handler,
    requires_approval=False,
)
