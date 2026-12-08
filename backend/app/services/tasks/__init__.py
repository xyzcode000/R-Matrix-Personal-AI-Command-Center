"""Task and project services (M7 work management)."""

from __future__ import annotations

from app.services.tasks.project_service import ProjectService
from app.services.tasks.task_service import TaskService

__all__ = ["ProjectService", "TaskService"]
