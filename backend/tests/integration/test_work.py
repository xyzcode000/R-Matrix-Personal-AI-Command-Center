from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import ValidationError
from app.core.timezone import (
    from_ist_string,
    from_utc_string,
    is_past,
    to_ist,
    utcnow_naive,
)
from app.models import OTPChallenge, Project, Task, TaskEvent
from app.models.work import Job
from app.repositories.work import JobRepository, TaskRepository
from app.services.notifications import email as email_module
from app.services.notifications.email import is_smtp_configured, send_email
from app.workers.job_runner import JobWorker, send_reminder_job
from app.services.auth.auth_service import hash_otp

TEST_USERNAME = "owner"
TEST_PASSWORD = "test-owner-password-2026"
OTP_CODE = "135790"

PROJECTS_URL = "/api/v1/projects"
TASKS_URL = "/api/v1/tasks"
JOBS_URL = "/api/v1/jobs"


# --------------------------------------------------------------------------
# Fixtures and helpers
# --------------------------------------------------------------------------


@pytest.fixture
def auth_client(client, owner, session_factory):
    login = client.post(
        "/api/v1/auth/login",
        json={"username": TEST_USERNAME, "password": TEST_PASSWORD},
    )
    assert login.status_code == 200
    challenge_id = login.json()["challenge_id"]

    async def _set_known_code() -> None:
        async with session_factory() as session:
            result = await session.execute(
                select(OTPChallenge).order_by(OTPChallenge.id.desc()).limit(1)
            )
            challenge = result.scalars().first()
            challenge.hashed_code = hash_otp(OTP_CODE)
            await session.commit()

    asyncio.run(_set_known_code())

    verified = client.post(
        "/api/v1/auth/verify-otp",
        json={"challenge_id": challenge_id, "otp_code": OTP_CODE},
    )
    assert verified.status_code == 200
    return client


def _create_project(client, **overrides) -> dict:
    body = {
        "name": "R Matrix Build",
        "priority": "critical",
        "description": "Building R Matrix milestone by milestone",
    }
    body.update(overrides)
    response = client.post(PROJECTS_URL, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def _create_task(client, **overrides) -> dict:
    body = {"title": "Complete M7 work management", "priority": "high"}
    body.update(overrides)
    response = client.post(TASKS_URL, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def _ist_string(when: datetime) -> str:
    """An IST wall-clock string for a naive-UTC datetime."""
    return to_ist(when)[: -len(" IST")]


# --------------------------------------------------------------------------
# Timezone utility
# --------------------------------------------------------------------------


def test_to_ist_none_returns_none():
    assert to_ist(None) is None


def test_to_ist_converts_utc_to_ist_string():
    assert to_ist(datetime(2026, 12, 15, 9, 0, 0)) == "2026-12-15 14:30 IST"


def test_from_ist_string_returns_naive_utc():
    assert from_ist_string("2026-12-15 14:30") == datetime(2026, 12, 15, 9, 0, 0)


def test_from_ist_string_accepts_t_separator():
    assert from_ist_string("2026-12-15T14:30") == datetime(2026, 12, 15, 9, 0, 0)


def test_from_utc_string_accepts_z_suffix():
    assert from_utc_string("2026-12-15T09:00:00Z") == datetime(2026, 12, 15, 9, 0, 0)


def test_from_utc_string_accepts_date_only():
    assert from_utc_string("2026-12-15") == datetime(2026, 12, 15, 0, 0, 0)


def test_from_ist_string_rejects_bad_input():
    with pytest.raises(ValidationError):
        from_ist_string("bad input")


def test_is_past_compares_naive_utc():
    assert is_past(utcnow_naive() - timedelta(minutes=1)) is True
    assert is_past(utcnow_naive() + timedelta(minutes=1)) is False
    assert is_past(None) is False


# --------------------------------------------------------------------------
# Projects
# --------------------------------------------------------------------------


def test_create_project(auth_client):
    project = _create_project(auth_client)

    assert project["id"] > 0
    assert project["name"] == "R Matrix Build"
    assert project["priority"] == "critical"
    assert project["status"] == "active"
    assert project["archived_at_utc"] is None
    assert project["created_at_ist"].endswith("IST")


def test_list_projects(auth_client):
    created = _create_project(auth_client)
    listed = auth_client.get(PROJECTS_URL)

    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [created["id"]]


def test_get_project(auth_client):
    created = _create_project(auth_client)
    fetched = auth_client.get(f"{PROJECTS_URL}/{created['id']}")

    assert fetched.status_code == 200
    assert fetched.json()["id"] == created["id"]


def test_get_project_of_other_owner_returns_404(auth_client, owner, session_factory):
    async def _foreign_project() -> int:
        async with session_factory() as session:
            project = Project(owner_id=owner.id + 999, name="Not mine")
            session.add(project)
            await session.commit()
            return project.id

    foreign_id = asyncio.run(_foreign_project())

    assert auth_client.get(f"{PROJECTS_URL}/{foreign_id}").status_code == 404


def test_patch_project_updates_name(auth_client):
    created = _create_project(auth_client)
    updated = auth_client.patch(
        f"{PROJECTS_URL}/{created['id']}", json={"name": "R Matrix v2"}
    )

    assert updated.status_code == 200
    assert updated.json()["name"] == "R Matrix v2"


def test_delete_project_archives_it(auth_client, session_factory):
    created = _create_project(auth_client)
    deleted = auth_client.delete(f"{PROJECTS_URL}/{created['id']}")

    assert deleted.status_code == 200
    assert deleted.json() == {"archived": True}

    async def _read() -> Project:
        async with session_factory() as session:
            return await session.get(Project, created["id"])

    project = asyncio.run(_read())
    # Archived, never deleted from the table.
    assert project.archived_at is not None
    assert project.status == "archived"


def test_archived_project_excluded_from_default_list(auth_client):
    created = _create_project(auth_client)
    auth_client.delete(f"{PROJECTS_URL}/{created['id']}")

    assert auth_client.get(PROJECTS_URL).json() == []
    archived = auth_client.get(PROJECTS_URL, params={"include_archived": True}).json()
    assert [row["id"] for row in archived] == [created["id"]]
    assert auth_client.get(f"{PROJECTS_URL}/{created['id']}").status_code == 404


# --------------------------------------------------------------------------
# Tasks and dual timezone rendering
# --------------------------------------------------------------------------


def test_create_task_stores_ist_input_as_utc(auth_client):
    project = _create_project(auth_client)
    task = _create_task(
        auth_client,
        project_id=project["id"],
        due_at="2026-12-20 18:00",
        reminder_at="2026-12-20 17:00",
    )

    assert task["project_id"] == project["id"]
    assert task["status"] == "pending"
    assert task["due_at_utc"] == "2026-12-20T12:30:00"
    assert task["due_at_ist"] == "2026-12-20 18:00 IST"
    assert task["reminder_at_utc"] == "2026-12-20T11:30:00"
    assert task["reminder_at_ist"] == "2026-12-20 17:00 IST"


def test_task_response_always_carries_both_timezones(auth_client):
    task = _create_task(auth_client, due_at="2026-12-20 18:00")

    assert task["due_at_utc"] is not None
    assert task["due_at_ist"] is not None
    assert task["created_at_utc"] is not None
    assert task["created_at_ist"] is not None

    fetched = auth_client.get(f"{TASKS_URL}/{task['id']}").json()
    assert fetched["due_at_utc"] == task["due_at_utc"]
    assert fetched["due_at_ist"] == task["due_at_ist"]


def test_due_at_ist_is_utc_plus_five_thirty(auth_client):
    task = _create_task(auth_client, due_at="2026-12-20 18:00")

    utc = datetime.fromisoformat(task["due_at_utc"])
    assert task["due_at_ist"] == f"{to_ist(utc)[: -len(' IST')]} IST"
    assert (utc + timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d %H:%M") == (
        "2026-12-20 18:00"
    )


def test_list_tasks_ordered_by_due_at(auth_client):
    later = _create_task(auth_client, title="later", due_at="2026-12-20 18:00")
    sooner = _create_task(auth_client, title="sooner", due_at="2026-12-16 09:00")
    undated = _create_task(auth_client, title="undated")

    listed = auth_client.get(TASKS_URL).json()
    assert [row["id"] for row in listed] == [sooner["id"], later["id"], undated["id"]]


def test_due_soon_returns_overdue_and_near_due(auth_client):
    overdue = _create_task(
        auth_client,
        title="overdue",
        due_at=_ist_string(utcnow_naive() - timedelta(hours=3)),
    )
    near = _create_task(
        auth_client,
        title="near",
        due_at=_ist_string(utcnow_naive() + timedelta(hours=2)),
    )
    _create_task(
        auth_client,
        title="far",
        due_at=_ist_string(utcnow_naive() + timedelta(days=30)),
    )

    listed = auth_client.get(f"{TASKS_URL}/due-soon", params={"within_hours": 24}).json()
    assert [row["id"] for row in listed] == [overdue["id"], near["id"]]


def test_due_soon_excludes_completed_tasks(auth_client):
    task = _create_task(
        auth_client,
        due_at=_ist_string(utcnow_naive() + timedelta(hours=1)),
    )
    auth_client.post(f"{TASKS_URL}/{task['id']}/complete")

    assert auth_client.get(f"{TASKS_URL}/due-soon").json() == []


def test_complete_task(auth_client):
    task = _create_task(auth_client, due_at="2026-12-20 18:00")
    completed = auth_client.post(f"{TASKS_URL}/{task['id']}/complete")

    assert completed.status_code == 200
    body = completed.json()
    assert body["status"] == "completed"
    assert body["completed_at_utc"] is not None
    assert body["completed_at_ist"].endswith("IST")


def test_complete_task_is_idempotent(auth_client):
    task = _create_task(auth_client)
    first = auth_client.post(f"{TASKS_URL}/{task['id']}/complete").json()
    second = auth_client.post(f"{TASKS_URL}/{task['id']}/complete").json()

    assert first["completed_at_utc"] == second["completed_at_utc"]
    history = auth_client.get(f"{TASKS_URL}/{task['id']}/history").json()
    assert [event["event_type"] for event in history].count("completed") == 1


def test_delete_task_soft_deletes(auth_client, session_factory):
    task = _create_task(auth_client)
    deleted = auth_client.delete(f"{TASKS_URL}/{task['id']}")

    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}

    async def _read() -> Task:
        async with session_factory() as session:
            return await session.get(Task, task["id"])

    row = asyncio.run(_read())
    # The row survives: deletion is a state, not a purge.
    assert row is not None
    assert row.deleted_at is not None
    assert row.status == "cancelled"
    assert row.completed_at is None


def test_completed_task_keeps_completion_when_deleted(auth_client, session_factory):
    task = _create_task(auth_client)
    auth_client.post(f"{TASKS_URL}/{task['id']}/complete")
    auth_client.delete(f"{TASKS_URL}/{task['id']}")

    async def _read() -> Task:
        async with session_factory() as session:
            return await session.get(Task, task["id"])

    row = asyncio.run(_read())
    assert row.deleted_at is not None
    assert row.completed_at is not None


def test_deleted_task_excluded_from_default_list(auth_client):
    kept = _create_task(auth_client, title="kept")
    removed = _create_task(auth_client, title="removed")
    auth_client.delete(f"{TASKS_URL}/{removed['id']}")

    listed = auth_client.get(TASKS_URL).json()
    assert [row["id"] for row in listed] == [kept["id"]]
    assert auth_client.get(f"{TASKS_URL}/{removed['id']}").status_code == 404


def test_task_reminder_after_due_returns_422(auth_client):
    response = auth_client.post(
        TASKS_URL,
        json={
            "title": "bad reminder",
            "due_at": "2026-12-20 18:00",
            "reminder_at": "2026-12-20 18:00",
        },
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_task_reminder_without_due_returns_422(auth_client):
    response = auth_client.post(
        TASKS_URL,
        json={"title": "reminder only", "reminder_at": "2026-12-20 17:00"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


# --------------------------------------------------------------------------
# Task history: real events only
# --------------------------------------------------------------------------


def test_history_after_create_has_only_created(auth_client):
    task = _create_task(auth_client, due_at="2026-12-20 18:00")
    history = auth_client.get(f"{TASKS_URL}/{task['id']}/history").json()

    assert [event["event_type"] for event in history] == ["created"]
    assert history[0]["new_value"]["title"] == "Complete M7 work management"
    assert history[0]["new_value"]["due_at_ist"] == "2026-12-20 18:00 IST"


def test_history_after_complete_shows_completed(auth_client):
    task = _create_task(auth_client)
    auth_client.post(f"{TASKS_URL}/{task['id']}/complete")
    history = auth_client.get(f"{TASKS_URL}/{task['id']}/history").json()

    assert [event["event_type"] for event in history] == ["created", "completed"]
    assert history[1]["new_value"]["status"] == "completed"


def test_history_after_reschedule_shows_rescheduled(auth_client):
    task = _create_task(auth_client, due_at="2026-12-20 18:00")
    auth_client.patch(f"{TASKS_URL}/{task['id']}", json={"due_at": "2026-12-22 09:00"})
    history = auth_client.get(f"{TASKS_URL}/{task['id']}/history").json()

    assert [event["event_type"] for event in history] == ["created", "rescheduled"]
    assert history[1]["old_value"]["due_at_ist"] == "2026-12-20 18:00 IST"
    assert history[1]["new_value"]["due_at_ist"] == "2026-12-22 09:00 IST"


def test_history_after_status_change_shows_status_changed(auth_client):
    task = _create_task(auth_client)
    auth_client.patch(f"{TASKS_URL}/{task['id']}", json={"status": "in_progress"})
    history = auth_client.get(f"{TASKS_URL}/{task['id']}/history").json()

    assert [event["event_type"] for event in history] == ["created", "status_changed"]
    assert history[1]["old_value"]["status"] == "pending"
    assert history[1]["new_value"]["status"] == "in_progress"


def test_history_is_ordered_chronologically(auth_client):
    task = _create_task(auth_client, due_at="2026-12-20 18:00")
    auth_client.patch(f"{TASKS_URL}/{task['id']}", json={"status": "in_progress"})
    auth_client.patch(f"{TASKS_URL}/{task['id']}", json={"due_at": "2026-12-22 09:00"})
    auth_client.post(f"{TASKS_URL}/{task['id']}/complete")
    history = auth_client.get(f"{TASKS_URL}/{task['id']}/history").json()

    assert [event["event_type"] for event in history] == [
        "created",
        "status_changed",
        "rescheduled",
        "completed",
    ]
    timestamps = [event["created_at_utc"] for event in history]
    assert timestamps == sorted(timestamps)


# --------------------------------------------------------------------------
# Durable job queue
# --------------------------------------------------------------------------


async def _enqueue(
    session_factory: async_sessionmaker[AsyncSession],
    job_type: str = "send_reminder",
    payload: dict | None = None,
    scheduled_at: datetime | None = None,
    max_attempts: int = 3,
) -> int:
    async with session_factory() as session:
        job = await JobRepository().enqueue(
            session,
            job_type,
            payload or {"task_id": 1, "owner_id": 1},
            scheduled_at=scheduled_at,
            max_attempts=max_attempts,
        )
        await session.commit()
        return job.id


async def _load_job(session_factory, job_id: int) -> Job:
    async with session_factory() as session:
        return await session.get(Job, job_id)


async def test_enqueue_creates_pending_job(session_factory):
    job_id = await _enqueue(session_factory)
    job = await _load_job(session_factory, job_id)

    assert job.status == "pending"
    assert job.attempts == 0
    assert job.owner_id is None


async def test_get_pending_returns_due_jobs(session_factory):
    job_id = await _enqueue(session_factory, scheduled_at=utcnow_naive() - timedelta(minutes=1))

    async with session_factory() as session:
        pending = await JobRepository().get_pending(session)

    assert [job.id for job in pending] == [job_id]


async def test_get_pending_excludes_future_jobs(session_factory):
    await _enqueue(session_factory, scheduled_at=utcnow_naive() + timedelta(hours=1))

    async with session_factory() as session:
        assert await JobRepository().get_pending(session) == []


async def test_claim_sets_running_and_counts_attempt(session_factory):
    job_id = await _enqueue(session_factory)

    async with session_factory() as session:
        job = await session.get(Job, job_id)
        await JobRepository().claim(session, job)
        await session.commit()

    job = await _load_job(session_factory, job_id)
    assert job.status == "running"
    assert job.attempts == 1
    assert job.started_at is not None


async def test_complete_sets_completed(session_factory):
    job_id = await _enqueue(session_factory)

    async with session_factory() as session:
        job = await session.get(Job, job_id)
        await JobRepository().claim(session, job)
        await JobRepository().complete(session, job)
        await session.commit()

    job = await _load_job(session_factory, job_id)
    assert job.status == "completed"
    assert job.finished_at is not None


async def test_fail_reschedules_while_attempts_remain(session_factory):
    job_id = await _enqueue(session_factory, max_attempts=3)

    async with session_factory() as session:
        job = await session.get(Job, job_id)
        await JobRepository().claim(session, job)
        await JobRepository().fail(session, job, "provider exploded")
        await session.commit()

    job = await _load_job(session_factory, job_id)
    assert job.status == "pending"
    assert job.attempts == 1
    assert job.scheduled_at > utcnow_naive()
    assert job.error_message == "provider exploded"


async def test_fail_marks_failed_when_attempts_exhausted(session_factory):
    job_id = await _enqueue(session_factory, max_attempts=1)

    async with session_factory() as session:
        job = await session.get(Job, job_id)
        await JobRepository().claim(session, job)
        await JobRepository().fail(session, job, "no more retries")
        await session.commit()

    job = await _load_job(session_factory, job_id)
    assert job.status == "failed"
    assert job.finished_at is not None
    assert job.error_message == "no more retries"


def test_task_with_reminder_enqueues_job(auth_client):
    task = _create_task(
        auth_client,
        due_at="2026-12-20 18:00",
        reminder_at="2026-12-20 17:00",
    )

    jobs = auth_client.get(JOBS_URL).json()
    assert len(jobs) == 1
    job = jobs[0]
    assert job["job_type"] == "send_reminder"
    assert job["status"] == "pending"
    assert job["scheduled_at_utc"] == "2026-12-20T11:30:00"
    assert job["scheduled_at_ist"] == "2026-12-20 17:00 IST"
    # The payload column may hold internal data and is never exposed.
    assert "payload" not in job
    assert task["reminder_sent"] is False


# --------------------------------------------------------------------------
# Job worker
# --------------------------------------------------------------------------


async def test_worker_processes_pending_job(session_factory):
    seen: list[dict] = []

    async def handler(session, payload):  # noqa: ANN001
        seen.append(payload)

    worker = JobWorker(session_factory, handlers={"test_job": handler})
    job_id = await _enqueue(session_factory, job_type="test_job", payload={"value": 42})

    processed = await worker.run_once()

    assert processed == 1
    assert seen == [{"value": 42}]
    assert (await _load_job(session_factory, job_id)).status == "completed"


async def test_worker_survives_failing_handler(session_factory):
    async def handler(session, payload):  # noqa: ANN001
        raise RuntimeError("handler exploded")

    worker = JobWorker(session_factory, handlers={"test_job": handler})
    job_id = await _enqueue(session_factory, job_type="test_job", max_attempts=3)

    processed = await worker.run_once()

    assert processed == 0
    job = await _load_job(session_factory, job_id)
    assert job.status == "pending"
    assert job.attempts == 1
    assert "handler exploded" in (job.error_message or "")


async def test_worker_skips_future_jobs(session_factory):
    seen: list[int] = []

    async def handler(session, payload):  # noqa: ANN001
        seen.append(1)

    worker = JobWorker(session_factory, handlers={"test_job": handler})
    job_id = await _enqueue(
        session_factory,
        job_type="test_job",
        scheduled_at=utcnow_naive() + timedelta(hours=2),
    )

    assert await worker.run_once() == 0
    assert seen == []
    assert (await _load_job(session_factory, job_id)).status == "pending"


async def test_send_reminder_without_smtp_logs_dev_only(
    session_factory, owner, monkeypatch, caplog
):
    monkeypatch.setattr(email_module.settings, "smtp_host", "")
    monkeypatch.setattr(email_module.settings, "smtp_user", "")
    monkeypatch.setattr(email_module.settings, "smtp_pass", "")

    now = utcnow_naive()
    async with session_factory() as session:
        task = Task(
            owner_id=owner.id,
            title="Ship M7",
            status="pending",
            priority="high",
            due_at_utc=now + timedelta(hours=2),
            reminder_at_utc=now - timedelta(minutes=5),
        )
        await TaskRepository().create(session, task)
        await session.commit()
        task_id = task.id

    with caplog.at_level(logging.INFO, logger="r_matrix.workers.job_runner"):
        async with session_factory() as session:
            await send_reminder_job(session, {"task_id": task_id, "owner_id": owner.id})

    assert "[DEV ONLY] Reminder would send:" in caplog.text
    assert "Ship M7" in caplog.text

    async with session_factory() as session:
        updated = await session.get(Task, task_id)
        events = await session.execute(
            select(TaskEvent).where(TaskEvent.task_id == task_id)
        )
        event_types = [event.event_type for event in events.scalars().all()]

    assert updated.reminder_sent is True
    assert "reminder_sent" in event_types


async def test_send_reminder_skips_completed_task(session_factory, owner):
    now = utcnow_naive()
    async with session_factory() as session:
        task = Task(
            owner_id=owner.id,
            title="Already done",
            status="completed",
            priority="low",
            due_at_utc=now,
            reminder_at_utc=now - timedelta(minutes=5),
            completed_at=now,
        )
        await TaskRepository().create(session, task)
        await session.commit()
        task_id = task.id

    async with session_factory() as session:
        await send_reminder_job(session, {"task_id": task_id, "owner_id": owner.id})

    async with session_factory() as session:
        assert (await session.get(Task, task_id)).reminder_sent is False


# --------------------------------------------------------------------------
# Email service
# --------------------------------------------------------------------------


def test_is_smtp_configured_false_without_host(monkeypatch):
    monkeypatch.setattr(email_module.settings, "smtp_host", "")
    monkeypatch.setattr(email_module.settings, "smtp_user", "owner@example.com")
    monkeypatch.setattr(email_module.settings, "smtp_pass", "secret")

    assert is_smtp_configured() is False


def test_send_email_returns_false_when_unconfigured(monkeypatch):
    monkeypatch.setattr(email_module.settings, "smtp_host", "")

    assert asyncio.run(send_email("owner@example.com", "Subject", "Body")) is False


def test_send_email_sends_subject_and_body(monkeypatch):
    monkeypatch.setattr(email_module.settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(email_module.settings, "smtp_port", 587)
    monkeypatch.setattr(email_module.settings, "smtp_user", "owner@example.com")
    monkeypatch.setattr(email_module.settings, "smtp_pass", "secret")
    monkeypatch.setattr(email_module.settings, "smtp_sender", "")

    sent: dict = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):  # noqa: ANN001
            sent["host"] = host
            sent["port"] = port

        def __enter__(self):
            return self

        def __exit__(self, *exc):  # noqa: ANN001
            return False

        def starttls(self):
            sent["starttls"] = True

        def login(self, user, password):  # noqa: ANN001
            sent["login"] = (user, password)

        def send_message(self, message):  # noqa: ANN001
            sent["message"] = message

    monkeypatch.setattr(email_module.smtplib, "SMTP", FakeSMTP)

    assert asyncio.run(send_email("rahil@example.com", "Task due", "Body text")) is True

    message = sent["message"]
    assert sent["host"] == "smtp.example.com"
    assert sent["starttls"] is True
    assert message["Subject"] == "Task due"
    assert message["To"] == "rahil@example.com"
    assert "Body text" in message.get_content()
