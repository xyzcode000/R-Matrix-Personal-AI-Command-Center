from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, ValidationError
from app.core.timezone import from_ist_string, to_ist, utcnow_naive
from app.models.work import TASK_PRIORITIES, TASK_STATUSES, Task, TaskEvent
from app.repositories.work import (
    JobRepository,
    ProjectRepository,
    TaskEventRepository,
    TaskRepository,
)
from app.services.tasks.common import validate_choice, validate_text

TASK_TITLE_MAX_CHARS = 300
UPDATABLE_FIELDS = (
    "title",
    "description",
    "status",
    "priority",
    "project_id",
    "due_at",
    "reminder_at",
)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


class TaskService:
    """Create, change and complete tasks, recording only what really happened."""

    def __init__(self) -> None:
        self.tasks = TaskRepository()
        self.projects = ProjectRepository()
        self.events = TaskEventRepository()
        self.jobs = JobRepository()

    async def _get_or_404(
        self, db: AsyncSession, task_id: int, owner_id: int
    ) -> Task:
        task = await self.tasks.get_by_id_and_owner(db, task_id, owner_id)
        if task is None:
            raise NotFoundError("Task not found.")
        return task

    async def _require_project(
        self, db: AsyncSession, project_id: int, owner_id: int
    ) -> None:
        project = await self.projects.get_by_id_and_owner(db, project_id, owner_id)
        if project is None:
            raise NotFoundError("Project not found.")

    @staticmethod
    def _validate_reminder(
        due_at: datetime | None, reminder_at: datetime | None
    ) -> None:
        if reminder_at is None:
            return
        if due_at is None:
            raise ValidationError("A reminder requires a due date.")
        if reminder_at >= due_at:
            raise ValidationError("Reminder must be before due date.")

    @staticmethod
    def _parse_optional_ist(value: object, field: str) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValidationError(
                f"{field} must be an IST datetime string like '2026-12-15 14:30'."
            )
        text = value.strip()
        if not text:
            return None
        return from_ist_string(text)

    @staticmethod
    def _snapshot(task: Task) -> dict:
        return {
            "title": task.title,
            "status": task.status,
            "priority": task.priority,
            "project_id": task.project_id,
            "due_at_utc": _iso(task.due_at_utc),
            "due_at_ist": to_ist(task.due_at_utc),
            "reminder_at_utc": _iso(task.reminder_at_utc),
            "reminder_at_ist": to_ist(task.reminder_at_utc),
        }

    async def _schedule_reminder(self, db: AsyncSession, task: Task) -> None:
        """Queue a durable reminder job; the caller commits it."""
        await self.jobs.enqueue(
            db,
            "send_reminder",
            {"task_id": task.id, "owner_id": task.owner_id},
            scheduled_at=task.reminder_at_utc,
            owner_id=task.owner_id,
        )

    async def create(
        self,
        db: AsyncSession,
        owner_id: int,
        title: str,
        description: str | None = None,
        project_id: int | None = None,
        priority: str = "medium",
        due_at_str: str | None = None,
        reminder_at_str: str | None = None,
    ) -> Task:
        clean_title = validate_text(title, "title", TASK_TITLE_MAX_CHARS)
        clean_priority = validate_choice(priority, TASK_PRIORITIES, "priority")
        if project_id is not None:
            await self._require_project(db, int(project_id), owner_id)

        due_at = self._parse_optional_ist(due_at_str, "due_at")
        reminder_at = self._parse_optional_ist(reminder_at_str, "reminder_at")
        self._validate_reminder(due_at, reminder_at)

        task = Task(
            owner_id=owner_id,
            project_id=project_id,
            title=clean_title,
            description=description.strip() if description and description.strip() else None,
            status="pending",
            priority=clean_priority,
            due_at_utc=due_at,
            reminder_at_utc=reminder_at,
        )
        await self.tasks.create(db, task)
        await db.commit()
        await db.refresh(task)

        if reminder_at is not None:
            await self._schedule_reminder(db, task)

        await self.events.record(
            db,
            task_id=task.id,
            owner_id=owner_id,
            event_type="created",
            new_value=self._snapshot(task),
        )
        await db.commit()
        await db.refresh(task)
        return task

    async def update(
        self,
        db: AsyncSession,
        task_id: int,
        owner_id: int,
        **fields: object,
    ) -> Task:
        task = await self._get_or_404(db, task_id, owner_id)

        unknown = [key for key in fields if key not in UPDATABLE_FIELDS]
        if unknown:
            raise ValidationError(
                "These fields cannot be updated: " + ", ".join(sorted(unknown))
            )

        old: dict[str, object] = {}
        new: dict[str, object] = {}

        if fields.get("title") is not None:
            value = validate_text(fields["title"], "title", TASK_TITLE_MAX_CHARS)
            if value != task.title:
                old["title"], new["title"] = task.title, value
                task.title = value

        if "description" in fields:
            raw = fields["description"]
            value = raw.strip() if isinstance(raw, str) else None
            value = value or None
            if value != task.description:
                old["description"], new["description"] = task.description, value
                task.description = value

        if fields.get("priority") is not None:
            value = validate_choice(
                str(fields["priority"]), TASK_PRIORITIES, "priority"
            )
            if value != task.priority:
                old["priority"], new["priority"] = task.priority, value
                task.priority = value

        if "project_id" in fields:
            value = fields["project_id"]
            if value is not None:
                await self._require_project(db, int(value), owner_id)
                value = int(value)
            if value != task.project_id:
                old["project_id"], new["project_id"] = task.project_id, value
                task.project_id = value

        due_at = task.due_at_utc
        reminder_at = task.reminder_at_utc
        if "due_at" in fields:
            due_at = self._parse_optional_ist(fields["due_at"], "due_at")
        if "reminder_at" in fields:
            reminder_at = self._parse_optional_ist(fields["reminder_at"], "reminder_at")
        self._validate_reminder(due_at, reminder_at)

        due_changed = False
        if due_at != task.due_at_utc:
            old["due_at_utc"], old["due_at_ist"] = (
                _iso(task.due_at_utc),
                to_ist(task.due_at_utc),
            )
            new["due_at_utc"], new["due_at_ist"] = _iso(due_at), to_ist(due_at)
            task.due_at_utc = due_at
            due_changed = True

        if reminder_at != task.reminder_at_utc:
            old["reminder_at_utc"], old["reminder_at_ist"] = (
                _iso(task.reminder_at_utc),
                to_ist(task.reminder_at_utc),
            )
            new["reminder_at_utc"], new["reminder_at_ist"] = (
                _iso(reminder_at),
                to_ist(reminder_at),
            )
            task.reminder_at_utc = reminder_at
            # A moved or cleared reminder is unsent again; a new job is queued
            # for the new time so the old schedule cannot fire twice.
            task.reminder_sent = False
            if reminder_at is not None:
                await self._schedule_reminder(db, task)

        if fields.get("status") is not None:
            value = validate_choice(str(fields["status"]), TASK_STATUSES, "status")
            if value != task.status:
                old["status"], new["status"] = task.status, value
                task.status = value
                # Completion time follows the status, never the other way round.
                if value == "completed":
                    if task.completed_at is None:
                        task.completed_at = utcnow_naive()
                else:
                    task.completed_at = None

        if not new:
            await db.commit()
            await db.refresh(task)
            return task

        if due_changed:
            event_type = "rescheduled"
        elif "status" in new:
            event_type = "status_changed"
        else:
            event_type = "updated"

        await db.flush()
        await db.commit()

        await self.events.record(
            db,
            task_id=task.id,
            owner_id=owner_id,
            event_type=event_type,
            old_value=old,
            new_value=new,
        )
        await db.commit()
        await db.refresh(task)
        return task

    async def complete(
        self,
        db: AsyncSession,
        task_id: int,
        owner_id: int,
    ) -> Task:
        task = await self._get_or_404(db, task_id, owner_id)
        # Idempotent: completing a completed task records no second event.
        if task.status == "completed" and task.completed_at is not None:
            return task

        old_status = task.status
        await self.tasks.mark_complete(db, task)
        await db.flush()
        await db.commit()

        await self.events.record(
            db,
            task_id=task.id,
            owner_id=owner_id,
            event_type="completed",
            old_value={"status": old_status, "completed_at_utc": None},
            new_value={
                "status": "completed",
                "completed_at_utc": _iso(task.completed_at),
                "completed_at_ist": to_ist(task.completed_at),
            },
        )
        await db.commit()
        await db.refresh(task)
        return task

    async def delete(
        self,
        db: AsyncSession,
        task_id: int,
        owner_id: int,
    ) -> None:
        task = await self._get_or_404(db, task_id, owner_id)
        old_status = task.status

        await self.tasks.soft_delete(db, task)
        await db.flush()
        await db.commit()

        await self.events.record(
            db,
            task_id=task.id,
            owner_id=owner_id,
            event_type="deleted",
            old_value={"status": old_status, "deleted_at_utc": None},
            new_value={
                "status": task.status,
                "deleted_at_utc": _iso(task.deleted_at),
            },
        )
        await db.commit()

    async def get_history(
        self,
        db: AsyncSession,
        task_id: int,
        owner_id: int,
    ) -> list[TaskEvent]:
        task = await self._get_or_404(db, task_id, owner_id)
        return await self.events.get_by_task(db, task.id)
