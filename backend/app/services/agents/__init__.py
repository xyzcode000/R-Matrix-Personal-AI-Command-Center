"""Agent workflows (M8): registry, orchestration and their definitions."""

from __future__ import annotations

from app.services.agents.orchestrator import AgentOrchestrator
from app.services.agents.registry import (
    AGENT_REGISTRY,
    get_agent,
    list_agents,
    register_agent,
)

__all__ = [
    "AGENT_REGISTRY",
    "AgentOrchestrator",
    "get_agent",
    "list_agents",
    "register_agent",
]
