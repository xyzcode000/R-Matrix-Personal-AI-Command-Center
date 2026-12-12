from __future__ import annotations

import json
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.core.timezone import utcnow_naive
from app.models.work import OPEN_TASK_STATUSES, Job, Project, Task, TaskEvent
from app.repositories.base import BaseRepository

# A failed job retries 5, 10, 15 ... minutes later (attempts already counted).
BACKOFF_MINUTES_PER_ATTEMPT = 5
ERROR_MESSAGE_MAX_CHARS = 500
# Columns the jobs API renders. ``payload`` is deliberately absent.
JOB_LIST_COLUMNS = (
    Job.id,
    Job.job_type,
    Job.status,
    Job.attempts,
    Job.max_attempts,
    Job.scheduled_at,
    Job.started_at,
    Job.finished_at,
    Job.error_message,
    Job.created_at,
)


class ProjectRepository(BaseRepository[Project]):
    """Owner-scoped access to projects.

    Every read filters by ``owner_id``; nothing here can cross owners.
    Like every repository, methods flush but never commit.
    """

    def __init__(self) -> None:
        super().__init__(Project)

    async def get_by_owner(
        self,
        session: AsyncSession,
        owner_id: int,
        status: str | None = None,
        include_archived: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Project]:
        statement = select(Project).where(Project.owner_id == owner_id)
        if not include_archived:
            statement = statement.where(Project.archived_at.is_(None))
        if status is not None:
            statement = statement.where(Project.status == status)

        statement = (
            statement.order_by(Project.created_at.desc(), Project.id.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def get_by_id_and_owner(
        self,
        session: AsyncSession,
        id: int,  # noqa: A002 - mirrors the API parameter name
        owner_id: int,
    ) -> Project | None:
        """A live project, or None when it is archived or owned by someone else."""
        statement = select(Project).where(
            Project.id == id,
            Project.owner_id == owner_id,
            Project.archived_at.is_(None),
        )
        result = await session.execute(statement)
        return result.scalars().first()

    async def archive(self, session: AsyncSession, project: Project) -> None:
        project.archived_at = utcnow_naive()
        project.status = "archived"
        await session.flush()


class TaskRepository(BaseRepository[Task]):
    """Owner-scoped access to tasks."""

    def __init__(self) -> None:
        super().__init__(Task)

    async def get_by_owner(
        self,
        session: AsyncSession,
        owner_id: int,
        status: str | None = None,
        project_id: int | None = None,
        include_deleted: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Task]:
        statement = select(Task).where(Task.owner_id == owner_id)
        if not include_deleted:
            statement = statement.where(Task.deleted_at.is_(None))
        if status is not None:
            statement = statement.where(Task.status == status)
        if project_id is not None:
            statement = statement.where(Task.project_id == project_id)

        # Due date first, undated tasks last; ``is_(None)`` sorts False before
        # True on every dialect, which is portable NULLS LAST.
        statement = (
            statement.order_by(
                Task.due_at_utc.is_(None),
                Task.due_at_utc.asc(),
                Task.created_at.asc(),
                Task.id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def get_by_id_and_owner(
        self,
        session: AsyncSession,
        id: int,  # noqa: A002 - mirrors the API parameter name
        owner_id: int,
    ) -> Task | None:
        """A live task, or None when it is deleted or owned by someone else."""
        statement = select(Task).where(
            Task.id == id,
            Task.owner_id == owner_id,
            Task.deleted_at.is_(None),
        )
        result = await session.execute(statement)
        return result.scalars().first()

    async def get_due_soon(
        self,
        session: AsyncSession,
        owner_id: int,
        within_hours: int = 24,
    ) -> list[Task]:
        """Open tasks due inside the window, including already-overdue ones."""
        horizon = utcnow_naive() + timedelta(hours=max(0, int(within_hours)))
        statement = (
            select(Task)
            .where(
                Task.owner_id == owner_id,
                Task.deleted_at.is_(None),
                Task.status.in_(OPEN_TASK_STATUSES),
                Task.due_at_utc.is_not(None),
                Task.due_at_utc <= horizon,
            )
            .order_by(Task.due_at_utc.asc(), Task.id.asc())
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def get_pending_reminders(
        self, session: AsyncSession
    ) -> list[Task]:
        """Every open task whose reminder time has arrived and not been sent."""
        now = utcnow_naive()
        statement = (
            select(Task)
            .where(
                Task.reminder_at_utc.is_not(None),
                Task.reminder_at_utc <= now,
                Task.reminder_sent.is_(False),
                Task.deleted_at.is_(None),
                Task.status.in_(OPEN_TASK_STATUSES),
            )
            .order_by(Task.reminder_at_utc.asc(), Task.id.asc())
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def mark_complete(self, session: AsyncSession, task: Task) -> None:
        task.status = "completed"
        task.completed_at = utcnow_naive()
        await session.flush()

    async def mark_reminder_sent(
        self, session: AsyncSession, task: Task
    ) -> None:
        task.reminder_sent = True
        await session.flush()

    async def soft_delete(self, session: AsyncSession, task: Task) -> None:
        """Deletion is its own operation: it cancels the task and hides it.

        Completion is never implied by deletion, so ``completed_at`` is left
        exactly as it was.
        """
        task.deleted_at = utcnow_naive()
        task.status = "cancelled"
        await session.flush()


class TaskEventRepository(BaseRepository[TaskEvent]):
    """Append-only history for tasks."""

    def __init__(self) -> None:
        super().__init__(TaskEvent)

    async def get_by_task(
        self,
        session: AsyncSession,
        task_id: int,
        limit: int = 50,
    ) -> list[TaskEvent]:
        statement = (
            select(TaskEvent)
            .where(TaskEvent.task_id == task_id)
            .order_by(TaskEvent.created_at.asc(), TaskEvent.id.asc())
            .limit(limit)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def record(
        self,
        session: AsyncSession,
        task_id: int,
        owner_id: int,
        event_type: str,
        old_value: dict | None = None,
        new_value: dict | None = None,
        note: str | None = None,
    ) -> TaskEvent:
        event = TaskEvent(
            task_id=task_id,
            owner_id=owner_id,
            event_type=event_type,
            old_value=json.dumps(old_value, default=str) if old_value else None,
            new_value=json.dumps(new_value, default=str) if new_value else None,
            note=note[:500] if note else None,
        )
        session.add(event)
        await session.flush()
        await session.refresh(event)
        return event


class JobRepository(BaseRepository[Job]):
    """Owner-agnostic queue access; the queue itself is shared."""

    def __init__(self) -> None:
        super().__init__(Job)

    async def get_pending(
        self,
        session: AsyncSession,
        limit: int = 50,
    ) -> list[Job]:
        """Due, pending jobs: earliest schedule first, unscheduled first of all."""
        now = utcnow_naive()
        statement = (
            select(Job)
            .where(
                Job.status == "pending",
                (Job.scheduled_at.is_(None)) | (Job.scheduled_at <= now),
            )
            .order_by(
                Job.scheduled_at.is_not(None),
                Job.scheduled_at.asc(),
                Job.created_at.asc(),
                Job.id.asc(),
            )
            .limit(limit)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def claim(self, session: AsyncSession, job: Job) -> None:
        job.status = "running"
        job.started_at = utcnow_naive()
        job.attempts = int(job.attempts or 0) + 1
        await session.flush()

    async def complete(self, session: AsyncSession, job: Job) -> None:
        job.status = "completed"
        job.finished_at = utcnow_naive()
        job.error_message = None
        await session.flush()

    async def fail(
        self,
        session: AsyncSession,
        job: Job,
        error: str,
    ) -> None:
        """Record a failure; retry with backoff until ``max_attempts`` is spent."""
        attempts = int(job.attempts or 0)
        job.error_message = (error or "")[:ERROR_MESSAGE_MAX_CHARS] or None
        if attempts < int(job.max_attempts or 0):
            job.status = "pending"
            job.scheduled_at = utcnow_naive() + timedelta(
                minutes=BACKOFF_MINUTES_PER_ATTEMPT * max(1, attempts)
            )
        else:
            job.status = "failed"
            job.finished_at = utcnow_naive()
        await session.flush()

    async def get_by_owner(
        self,
        session: AsyncSession,
        owner_id: int,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Job]:
        """Jobs the owner may inspect; newest first.

        Only the listed columns are read. ``payload`` is a text column that the
        API never returns, so loading it would move data nobody shows.
        """
        statement = (
            select(Job)
            .options(load_only(*JOB_LIST_COLUMNS))
            .where(Job.owner_id == owner_id)
        )
        if status is not None:
            statement = statement.where(Job.status == status)
        statement = (
            statement.order_by(Job.created_at.desc(), Job.id.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def reset_stale_running(
        self,
        session: AsyncSession,
        older_than_minutes: int = 10,
    ) -> int:
        """Queue again every job a crashed process left ``running``.

        Called once at startup. A job whose ``started_at`` is older than the
        threshold cannot still be running in this process, so it is pending
        again and the worker will pick it up. ``attempts`` is kept, so a job
        that crashes the process repeatedly still stops after ``max_attempts``.
        """
        cutoff = utcnow_naive() - timedelta(minutes=max(1, int(older_than_minutes)))
        statement = (
            update(Job)
            .where(
                Job.status == "running",
                Job.started_at.is_not(None),
                Job.started_at <= cutoff,
            )
            .values(
                status="pending",
                started_at=None,
                scheduled_at=None,
                finished_at=None,
                error_message=None,
            )
        )
        result = await session.execute(statement)
        await session.flush()
        return int(result.rowcount or 0)

    async def enqueue(
        self,
        session: AsyncSession,
        job_type: str,
        payload: dict,
        scheduled_at: datetime | None = None,
        owner_id: int | None = None,
        max_attempts: int = 3,
    ) -> Job:
        job = Job(
            job_type=job_type,
            payload=json.dumps(payload, default=str),
            status="pending",
            attempts=0,
            max_attempts=max(1, int(max_attempts)),
            scheduled_at=scheduled_at,
            owner_id=owner_id,
        )
        session.add(job)
        await session.flush()
        await session.refresh(job)
        return job
