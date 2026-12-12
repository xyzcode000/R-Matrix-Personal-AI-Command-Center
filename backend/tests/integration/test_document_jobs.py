"""Upload must return at once; extraction runs as a durable job."""

from __future__ import annotations

import asyncio
import time
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.security import hash_otp
from app.core.timezone import utcnow_naive
from app.models import Job, OTPChallenge
from app.repositories.work import JobRepository
from app.services.documents import processor as processor_module
from app.services.documents import storage as storage_module
from app.workers.job_runner import recover_stale_jobs
from tests.support import wait_until_processed

DOCS_URL = "/api/v1/documents"
TEST_USERNAME = "owner"
TEST_PASSWORD = "test-owner-password-2026"
OTP_CODE = "246810"

TEXT = "R Matrix keeps the vault readable. ".encode("utf-8") * 4


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(
        storage_module.settings, "file_storage_root", str(tmp_path / "file_storage")
    )
    return tmp_path / "file_storage"


@pytest.fixture
def auth_client(client, owner, session_factory):
    start = client.post(
        "/api/v1/auth/login",
        json={"username": TEST_USERNAME, "password": TEST_PASSWORD},
    )
    assert start.status_code == 200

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
        json={"challenge_id": start.json()["challenge_id"], "otp_code": OTP_CODE},
    )
    assert verified.status_code == 200
    return client


def _upload(client, filename: str = "notes.txt", content: bytes | None = None):
    return client.post(
        f"{DOCS_URL}/upload",
        files={"file": (filename, content if content is not None else TEXT, "text/plain")},
    )


def _load_job(session_factory, job_id: int) -> Job:
    async def _run() -> Job:
        async with session_factory() as session:
            job = await session.get(Job, job_id)
            assert job is not None
            return job

    return asyncio.run(_run())


def test_upload_returns_before_a_slow_extractor_finishes(
    auth_client, monkeypatch
) -> None:
    def _slow(path):  # noqa: ANN001
        time.sleep(1.5)
        return [{"page": 1, "text": "Slow but readable text for the job test."}]

    monkeypatch.setattr(processor_module, "get_extractor", lambda mime, path: _slow)

    started = time.perf_counter()
    response = _upload(auth_client)
    elapsed = time.perf_counter() - started

    assert response.status_code == 202
    assert response.json()["status"] == "processing"
    # The extractor sleeps 1.5 s, so the request cannot have waited for it.
    assert elapsed < 1.0

    finished = wait_until_processed(auth_client, response.json()["id"])
    assert finished.json()["status"] == "ready"


def test_upload_queues_one_job_with_a_single_attempt(auth_client, session_factory) -> None:
    response = _upload(auth_client)

    assert response.status_code == 202
    job = _load_job(session_factory, response.json()["job_id"])
    assert job.job_type == "process_document"
    assert job.max_attempts == 1


def test_job_completes_and_the_row_records_it(auth_client, session_factory) -> None:
    response = _upload(auth_client)

    document = wait_until_processed(auth_client, response.json()["id"]).json()
    job = _load_job(session_factory, response.json()["job_id"])

    assert document["status"] == "ready"
    assert document["chunk_count"] >= 1
    assert job.status == "completed"
    assert job.attempts == 1
    assert job.finished_at is not None


def test_failed_extraction_marks_document_and_job_failed(
    auth_client, session_factory, monkeypatch
) -> None:
    def _broken(path):  # noqa: ANN001
        raise ValueError("Unsupported format.")

    monkeypatch.setattr(processor_module, "get_extractor", lambda mime, path: _broken)

    response = _upload(auth_client)
    document = wait_until_processed(auth_client, response.json()["id"]).json()
    job = _load_job(session_factory, response.json()["job_id"])

    assert document["status"] == "failed"
    assert "Unsupported format." in document["error_message"]
    assert job.status == "failed"
    assert "processing did not finish" in job.error_message


def test_stale_running_job_is_requeued_on_startup(session_factory) -> None:
    async def _run() -> tuple[int, int]:
        repository = JobRepository()
        async with session_factory() as session:
            stale = await repository.enqueue(
                session, "process_document", {"document_id": 1, "owner_id": 1}
            )
            fresh = await repository.enqueue(
                session, "process_document", {"document_id": 2, "owner_id": 1}
            )
            await session.commit()
            stale_id, fresh_id = stale.id, fresh.id

        async with session_factory() as session:
            stale_row = await session.get(Job, stale_id)
            fresh_row = await session.get(Job, fresh_id)
            stale_row.status = "running"
            stale_row.started_at = utcnow_naive() - timedelta(minutes=15)
            fresh_row.status = "running"
            fresh_row.started_at = utcnow_naive() - timedelta(minutes=1)
            await session.commit()

        # A restart runs exactly this once, before the worker starts.
        return await recover_stale_jobs(session_factory), stale_id, fresh_id

    recovered, stale_id, fresh_id = asyncio.run(_run())

    assert recovered == 1
    assert _load_job(session_factory, stale_id).status == "pending"
    assert _load_job(session_factory, stale_id).started_at is None
    assert _load_job(session_factory, fresh_id).status == "running"


def test_a_busy_worker_is_not_kicked_twice(auth_client) -> None:
    """Two uploads in a row still start their jobs; nothing is lost."""
    first = _upload(auth_client, "first.txt")
    second = _upload(auth_client, "second.txt")

    assert first.status_code == 202
    assert second.status_code == 202
    assert wait_until_processed(auth_client, first.json()["id"]).json()["status"] == "ready"
    assert wait_until_processed(auth_client, second.json()["id"]).json()["status"] == "ready"
