from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PKMixin, TimestampMixin

# The only values the services, routes and queries accept.
PROJECT_STATUSES = ("active", "paused", "completed", "archived")
PROJECT_PRIORITIES = ("low", "medium", "high", "critical")
TASK_STATUSES = ("pending", "in_progress", "completed", "cancelled")
TASK_PRIORITIES = ("low", "medium", "high", "critical")
TASK_EVENT_TYPES = (
    "created",
    "updated",
    "status_changed",
    "rescheduled",
    "completed",
    "reopened",
    "deleted",
    "reminder_sent",
)
JOB_TYPES = ("send_reminder", "process_document", "extract_memory")
JOB_STATUSES = ("pending", "running", "completed", "failed", "cancelled")

# Task states that still deserve reminders or a place in the due list.
OPEN_TASK_STATUSES = ("pending", "in_progress")


class Project(Base, PKMixin, TimestampMixin):
    """A body of work that tasks belong to."""

    __tablename__ = "projects"
    __table_args__ = (
        Index("ix_projects_owner_status", "owner_id", "status"),
    )

    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owner_profiles.id"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "active", "paused", "completed" or "archived".
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="active"
    )
    # "low", "medium", "high" or "critical".
    priority: Mapped[str] = mapped_column(
        String(20), nullable=False, default="medium"
    )
    start_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    end_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # JSON string for extra, non-queryable fields.
    metadata_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Set by archive(); archived projects stay in the table but leave the list.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Task(Base, PKMixin, TimestampMixin):
    """One actionable item, with times stored UTC and displayed IST."""

    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_owner_status", "owner_id", "status"),
        Index("ix_tasks_owner_due_at", "owner_id", "due_at_utc"),
    )

    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owner_profiles.id"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "pending", "in_progress", "completed" or "cancelled".
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="pending"
    )
    priority: Mapped[str] = mapped_column(
        String(20), nullable=False, default="medium"
    )
    # Naive UTC; the API always renders IST alongside it.
    due_at_utc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reminder_at_utc: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    reminder_sent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    # Soft delete: a deleted task keeps its history but leaves every list.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TaskEvent(Base, PKMixin, TimestampMixin):
    """One real thing that happened to a task.

    History is these rows and nothing else: no event is ever synthesised, so
    an empty history means the task genuinely has no recorded events.
    """

    __tablename__ = "task_events"
    __table_args__ = (
        Index("ix_task_events_task_created", "task_id", "created_at"),
    )

    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id"),
        nullable=False,
        index=True,
    )
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owner_profiles.id"),
        nullable=False,
    )
    # "created", "updated", "status_changed", "rescheduled", "completed",
    # "reopened", "deleted" or "reminder_sent".
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    # JSON string of the changed fields before the change.
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    # JSON string of the changed fields after the change.
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)


class Job(Base, PKMixin, TimestampMixin):
    """A durable unit of background work.

    The table is the queue: a job survives a server restart because the row (and
    its status) lives in the database, not in memory.
    """

    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_status_scheduled", "status", "scheduled_at"),
        Index("ix_jobs_type_status", "job_type", "status"),
    )

    # "send_reminder", "process_document" or "extract_memory".
    job_type: Mapped[str] = mapped_column(String(50), nullable=False)
    # JSON string; never rendered by the API.
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    # "pending", "running", "completed", "failed" or "cancelled".
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending"
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    # When to run (naive UTC); NULL means "as soon as possible".
    scheduled_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_id: Mapped[int | None] = mapped_column(
        ForeignKey("owner_profiles.id"),
        nullable=True,
        index=True,
    )
