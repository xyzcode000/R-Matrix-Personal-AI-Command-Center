from __future__ import annotations

import json
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import require_auth
from app.core.errors import NotFoundError
from app.core.timezone import to_ist
from app.db import get_db
from app.models.auth import Session
from app.models.work import (
    PROJECT_PRIORITIES,
    PROJECT_STATUSES,
    TASK_PRIORITIES,
    TASK_STATUSES,
    Job,
    Project,
    Task,
    TaskEvent,
)
from app.repositories.work import JobRepository, ProjectRepository, TaskRepository
from app.services.tasks.project_service import ProjectService
from app.services.tasks.task_service import TaskService

logger = logging.getLogger("r_matrix.api.work")

router = APIRouter(prefix="/api/v1", tags=["work"])

DEFAULT_PROJECT_LIMIT = 50
DEFAULT_TASK_LIMIT = 100
DEFAULT_JOB_LIMIT = 50
MAX_PAGE_LIMIT = 200


# --------------------------------------------------------------------------
# Request bodies
# --------------------------------------------------------------------------


def _known(values: tuple[str, ...], field: str):
    def _validator(cls, value: str | None) -> str | None:  # noqa: ANN001
        if value is None:
            return None
        normalised = value.strip().lower()
        if normalised not in values:
            raise ValueError(f"{field} must be one of: " + ", ".join(values))
        return normalised

    return _validator


class ProjectCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    priority: str = "medium"
    status: str = "active"
    start_date: str | None = None
    end_date: str | None = None

    @field_validator("name")
    @classmethod
    def name_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("name must not be empty")
        return stripped

    _priority = field_validator("priority")(classmethod(_known(PROJECT_PRIORITIES, "priority")))
    _status = field_validator("status")(classmethod(_known(PROJECT_STATUSES, "status")))


class ProjectUpdateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    description: str | None = None
    priority: str | None = None
    status: str | None = None
    start_date: str | None = None
    end_date: str | None = None

    @field_validator("name")
    @classmethod
    def name_must_not_be_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("name must not be empty")
        return stripped

    _priority = field_validator("priority")(classmethod(_known(PROJECT_PRIORITIES, "priority")))
    _status = field_validator("status")(classmethod(_known(PROJECT_STATUSES, "status")))


class TaskCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = None
    project_id: int | None = None
    priority: str = "medium"
    # IST wall-clock strings: "YYYY-MM-DD HH:MM".
    due_at: str | None = None
    reminder_at: str | None = None

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("title must not be empty")
        return stripped

    _priority = field_validator("priority")(classmethod(_known(TASK_PRIORITIES, "priority")))


class TaskUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    description: str | None = None
    project_id: int | None = None
    status: str | None = None
    priority: str | None = None
    due_at: str | None = None
    reminder_at: str | None = None

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("title must not be empty")
        return stripped

    _status = field_validator("status")(classmethod(_known(TASK_STATUSES, "status")))
    _priority = field_validator("priority")(classmethod(_known(TASK_PRIORITIES, "priority")))


# --------------------------------------------------------------------------
# Payloads: every datetime is rendered twice, UTC and IST, never once
# --------------------------------------------------------------------------


def _utc(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def project_payload(project: Project) -> dict:
    return {
        "id": project.id,
        "name": project.name,
        "description": project.description,
        "status": project.status,
        "priority": project.priority,
        "start_date_utc": _utc(project.start_date),
        "start_date_ist": to_ist(project.start_date),
        "end_date_utc": _utc(project.end_date),
        "end_date_ist": to_ist(project.end_date),
        "archived_at_utc": _utc(project.archived_at),
        "archived_at_ist": to_ist(project.archived_at),
        "created_at_utc": _utc(project.created_at),
        "created_at_ist": to_ist(project.created_at),
    }


def task_payload(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description,
        "project_id": task.project_id,
        "status": task.status,
        "priority": task.priority,
        "due_at_utc": _utc(task.due_at_utc),
        "due_at_ist": to_ist(task.due_at_utc),
        "reminder_at_utc": _utc(task.reminder_at_utc),
        "reminder_at_ist": to_ist(task.reminder_at_utc),
        "reminder_sent": bool(task.reminder_sent),
        "completed_at_utc": _utc(task.completed_at),
        "completed_at_ist": to_ist(task.completed_at),
        "deleted_at_utc": _utc(task.deleted_at),
        "created_at_utc": _utc(task.created_at),
        "created_at_ist": to_ist(task.created_at),
    }


def _json_or_none(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def event_payload(event: TaskEvent) -> dict:
    return {
        "id": event.id,
        "task_id": event.task_id,
        "event_type": event.event_type,
        "old_value": _json_or_none(event.old_value),
        "new_value": _json_or_none(event.new_value),
        "note": event.note,
        "created_at_utc": _utc(event.created_at),
        "created_at_ist": to_ist(event.created_at),
    }


def job_payload(job: Job) -> dict:
    # The payload column is deliberately absent: it may hold internal data.
    return {
        "id": job.id,
        "job_type": job.job_type,
        "status": job.status,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "scheduled_at_utc": _utc(job.scheduled_at),
        "scheduled_at_ist": to_ist(job.scheduled_at),
        "started_at_utc": _utc(job.started_at),
        "finished_at_utc": _utc(job.finished_at),
        "error_message": job.error_message,
        "created_at_utc": _utc(job.created_at),
        "created_at_ist": to_ist(job.created_at),
    }


# --------------------------------------------------------------------------
# Projects
# --------------------------------------------------------------------------


@router.post("/projects")
async def create_project(
    payload: ProjectCreateRequest,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    project = await ProjectService().create(
        db,
        auth.owner_id,
        payload.name,
        description=payload.description,
        priority=payload.priority,
        status=payload.status,
        start_date_str=payload.start_date,
        end_date_str=payload.end_date,
    )
    return project_payload(project)


@router.get("/projects")
async def list_projects(
    status: str | None = None,
    include_archived: bool = False,
    limit: int = Query(default=DEFAULT_PROJECT_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    rows = await ProjectRepository().get_by_owner(
        db,
        auth.owner_id,
        status=status,
        include_archived=include_archived,
        limit=limit,
        offset=offset,
    )
    return [project_payload(row) for row in rows]


@router.get("/projects/{project_id}")
async def get_project(
    project_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    project = await _project_or_404(db, project_id, auth.owner_id)
    return project_payload(project)


@router.patch("/projects/{project_id}")
async def update_project(
    project_id: int,
    payload: ProjectUpdateRequest,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    fields = payload.model_dump(exclude_unset=True)
    project = await ProjectService().update(db, project_id, auth.owner_id, **fields)
    return project_payload(project)


@router.delete("/projects/{project_id}")
async def archive_project(
    project_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await ProjectService().archive(db, project_id, auth.owner_id)
    return {"archived": True}


# --------------------------------------------------------------------------
# Tasks
# --------------------------------------------------------------------------


@router.post("/tasks")
async def create_task(
    payload: TaskCreateRequest,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    task = await TaskService().create(
        db,
        auth.owner_id,
        payload.title,
        description=payload.description,
        project_id=payload.project_id,
        priority=payload.priority,
        due_at_str=payload.due_at,
        reminder_at_str=payload.reminder_at,
    )
    return task_payload(task)


@router.get("/tasks")
async def list_tasks(
    status: str | None = None,
    project_id: int | None = None,
    limit: int = Query(default=DEFAULT_TASK_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    rows = await TaskRepository().get_by_owner(
        db,
        auth.owner_id,
        status=status,
        project_id=project_id,
        limit=limit,
        offset=offset,
    )
    return [task_payload(row) for row in rows]


@router.get("/tasks/due-soon")
async def list_due_soon(
    within_hours: int = Query(default=24, ge=0, le=8760),
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    rows = await TaskRepository().get_due_soon(
        db, auth.owner_id, within_hours=within_hours
    )
    return [task_payload(row) for row in rows]


@router.get("/tasks/{task_id}")
async def get_task(
    task_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    task = await _task_or_404(db, task_id, auth.owner_id)
    return task_payload(task)


@router.patch("/tasks/{task_id}")
async def update_task(
    task_id: int,
    payload: TaskUpdateRequest,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    fields = payload.model_dump(exclude_unset=True)
    task = await TaskService().update(db, task_id, auth.owner_id, **fields)
    return task_payload(task)


@router.post("/tasks/{task_id}/complete")
async def complete_task(
    task_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    task = await TaskService().complete(db, task_id, auth.owner_id)
    return task_payload(task)


@router.delete("/tasks/{task_id}")
async def delete_task(
    task_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await TaskService().delete(db, task_id, auth.owner_id)
    return {"deleted": True}


@router.get("/tasks/{task_id}/history")
async def task_history(
    task_id: int,
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    events = await TaskService().get_history(db, task_id, auth.owner_id)
    return [event_payload(event) for event in events]


# --------------------------------------------------------------------------
# Jobs (read-only inspection; the payload column is never exposed)
# --------------------------------------------------------------------------


@router.get("/jobs")
async def list_jobs(
    status: str | None = None,
    limit: int = Query(default=DEFAULT_JOB_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    auth: Session = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    rows = await JobRepository().get_by_owner(
        db, auth.owner_id, status=status, limit=limit, offset=offset
    )
    return [job_payload(row) for row in rows]


async def _project_or_404(
    db: AsyncSession, project_id: int, owner_id: int
) -> Project:
    project = await ProjectRepository().get_by_id_and_owner(db, project_id, owner_id)
    if project is None:
        raise NotFoundError("Project not found.")
    return project


async def _task_or_404(db: AsyncSession, task_id: int, owner_id: int) -> Task:
    task = await TaskRepository().get_by_id_and_owner(db, task_id, owner_id)
    if task is None:
        raise NotFoundError("Task not found.")
    return task
