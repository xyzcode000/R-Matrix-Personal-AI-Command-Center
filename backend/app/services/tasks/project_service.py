from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, ValidationError
from app.core.timezone import from_ist_string, from_utc_string
from app.models.work import PROJECT_PRIORITIES, PROJECT_STATUSES, Project
from app.repositories.work import ProjectRepository
from app.services.tasks.common import validate_choice, validate_text, write_audit

PROJECT_NAME_MAX_CHARS = 200
UPDATABLE_FIELDS = (
    "name",
    "description",
    "status",
    "priority",
    "start_date",
    "end_date",
)


def _parse_project_date(value: str | None, field: str) -> datetime | None:
    """Parse an ISO/UTC date first, then fall back to an IST wall-clock string.

    A value that parses as both is treated as UTC, which keeps ISO input
    unambiguous; IST input only reaches the fallback when it is not valid ISO.
    """
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return from_utc_string(text)
    except ValidationError:
        pass
    try:
        return from_ist_string(text)
    except ValidationError as exc:
        raise ValidationError(
            f"{field} must be an ISO date like '2026-12-15' or an IST "
            "datetime like '2026-12-15 14:30'."
        ) from exc


class ProjectService:
    """Create, update and archive projects for one owner."""

    def __init__(self) -> None:
        self.projects = ProjectRepository()

    async def _get_or_404(
        self, db: AsyncSession, project_id: int, owner_id: int
    ) -> Project:
        project = await self.projects.get_by_id_and_owner(db, project_id, owner_id)
        if project is None:
            raise NotFoundError("Project not found.")
        return project

    async def create(
        self,
        db: AsyncSession,
        owner_id: int,
        name: str,
        description: str | None = None,
        priority: str = "medium",
        status: str = "active",
        start_date_str: str | None = None,
        end_date_str: str | None = None,
    ) -> Project:
        project = Project(
            owner_id=owner_id,
            name=validate_text(name, "name", PROJECT_NAME_MAX_CHARS),
            description=description.strip() if description else None,
            priority=validate_choice(priority, PROJECT_PRIORITIES, "priority"),
            status=validate_choice(status, PROJECT_STATUSES, "status"),
            start_date=_parse_project_date(start_date_str, "start_date"),
            end_date=_parse_project_date(end_date_str, "end_date"),
        )
        await self.projects.create(db, project)
        await db.commit()
        await db.refresh(project)

        await write_audit(
            db,
            owner_id,
            "project_created",
            f"project:{project.id}",
            f"status={project.status} priority={project.priority}",
        )
        return project

    async def update(
        self,
        db: AsyncSession,
        project_id: int,
        owner_id: int,
        **fields: object,
    ) -> Project:
        project = await self._get_or_404(db, project_id, owner_id)

        unknown = [key for key in fields if key not in UPDATABLE_FIELDS]
        if unknown:
            raise ValidationError(
                "These fields cannot be updated: " + ", ".join(sorted(unknown))
            )

        for key, value in fields.items():
            if key == "name":
                project.name = validate_text(
                    value, "name", PROJECT_NAME_MAX_CHARS
                )
            elif key == "description":
                project.description = (
                    value.strip() if isinstance(value, str) and value.strip() else None
                )
            elif key == "status":
                project.status = validate_choice(
                    str(value), PROJECT_STATUSES, "status"
                )
            elif key == "priority":
                project.priority = validate_choice(
                    str(value), PROJECT_PRIORITIES, "priority"
                )
            elif key == "start_date":
                project.start_date = _parse_project_date(
                    None if value is None else str(value), "start_date"
                )
            elif key == "end_date":
                project.end_date = _parse_project_date(
                    None if value is None else str(value), "end_date"
                )

        await db.flush()
        await db.commit()
        await db.refresh(project)

        await write_audit(
            db,
            owner_id,
            "project_updated",
            f"project:{project.id}",
            f"fields={','.join(sorted(fields))}",
        )
        return project

    async def archive(
        self,
        db: AsyncSession,
        project_id: int,
        owner_id: int,
    ) -> Project:
        project = await self._get_or_404(db, project_id, owner_id)

        # Idempotent: archiving an archived project is a no-op, not an error.
        if project.archived_at is None:
            await self.projects.archive(db, project)
            await db.commit()
            await db.refresh(project)
            await write_audit(
                db,
                owner_id,
                "project_archived",
                f"project:{project.id}",
            )
        return project
