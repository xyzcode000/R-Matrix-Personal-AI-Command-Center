from __future__ import annotations

import inspect
import logging
from collections.abc import Callable
from datetime import datetime, timezone

logger = logging.getLogger("r_matrix.ai.tools")

# name -> {"name", "description", "parameters", "handler"}
TOOL_REGISTRY: dict[str, dict] = {}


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


async def execute_tool(name: str, arguments: dict) -> dict:
    """Run a registered tool. Never raises.

    Only the tool name and success/failure are logged: arguments and results
    can contain private content.
    """
    tool = TOOL_REGISTRY.get(name)
    if tool is None:
        logger.warning("Tool execution rejected: unknown tool name=%s", name)
        return {"result": None, "error": "Unknown tool."}

    try:
        result = tool["handler"](**(arguments or {}))
        if inspect.isawaitable(result):
            result = await result
    except Exception as exc:  # noqa: BLE001 - tools must not break the turn
        logger.warning(
            "Tool execution failed: name=%s error=%s", name, type(exc).__name__
        )
        return {"result": None, "error": "Tool execution failed."}

    logger.info("Tool executed: name=%s", name)
    return {"result": result, "error": None}


register_tool(
    name="get_current_time",
    description="Returns the current date and time in the owner's timezone.",
    parameters={"type": "object", "properties": {}, "required": []},
    handler=lambda **_: {
        "datetime": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    },
)
