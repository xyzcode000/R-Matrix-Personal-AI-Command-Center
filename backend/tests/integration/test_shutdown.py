"""Shutdown must always finish quickly, even with a job in flight.

Regression guard for the hang fixed in "Backend fix: clean worker shutdown".
Before the fix, a job poll that was cancelled during shutdown left an aiosqlite
connection whose worker thread had stopped. The event loop then waited forever
for that connection to close, so the process never exited (seen as a test run
stuck with no output, and as a hung server stop).
"""

from __future__ import annotations

import asyncio
import time

from sqlalchemy import select

from app.api.v1.auth import COOKIE_NAME
from app.core.security import hash_otp
from app.models import OTPChallenge
from app.services.documents import storage as storage_module
from tests.conftest import BrowserTestClient
from tests.support import wait_until_processed

DOCS_URL = "/api/v1/documents"
TEST_USERNAME = "owner"
TEST_PASSWORD = "test-owner-password-2026"
OTP_CODE = "246810"

# The fix allows a running poll to finish for at most 5 seconds. A shutdown that
# takes longer than this bound means the wait did not work.
SHUTDOWN_BUDGET_SECONDS = 5.0
SHUTDOWN_ROUNDS = 20

TEXT = b"R Matrix keeps the vault readable. " * 4


def _authenticate(client, session_factory) -> str:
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
    token = client.cookies.get(COOKIE_NAME)
    assert token
    return token


def test_every_shutdown_finishes_within_the_budget(
    client, owner, session_factory, tmp_path, monkeypatch
) -> None:
    """Start and stop the app 20 times, each with a document job in flight."""
    monkeypatch.setattr(
        storage_module.settings, "file_storage_root", str(tmp_path / "file_storage")
    )
    token = _authenticate(client, session_factory)

    durations: list[float] = []
    for round_number in range(SHUTDOWN_ROUNDS):
        started = time.perf_counter()
        # A fresh app instance each round: entering runs the real startup and
        # leaving runs the real shutdown, exactly like a server restart.
        with BrowserTestClient(app=client.app, cookies={COOKIE_NAME: token}) as fresh:
            upload = fresh.post(
                f"{DOCS_URL}/upload",
                files={
                    "file": (
                        f"round-{round_number}.txt",
                        TEXT,
                        "text/plain",
                    )
                },
            )
            assert upload.status_code == 202
            assert upload.json()["status"] == "processing"
            # Leave immediately: the process_document job is still in flight.
        durations.append(time.perf_counter() - started)

    assert len(durations) == SHUTDOWN_ROUNDS
    slowest = max(durations)
    assert slowest < SHUTDOWN_BUDGET_SECONDS, (
        f"a shutdown took {slowest:.2f}s (budget {SHUTDOWN_BUDGET_SECONDS}s): "
        f"every duration was {[round(d, 2) for d in durations]}"
    )


def test_the_job_left_in_flight_still_completes(client, owner, session_factory, tmp_path, monkeypatch) -> None:
    """The bounded wait must not lose the work a shutdown interrupted."""
    monkeypatch.setattr(
        storage_module.settings, "file_storage_root", str(tmp_path / "file_storage")
    )
    token = _authenticate(client, session_factory)

    with BrowserTestClient(app=client.app, cookies={COOKIE_NAME: token}) as fresh:
        upload = fresh.post(
            f"{DOCS_URL}/upload",
            files={"file": ("in-flight.txt", TEXT, "text/plain")},
        )
        document_id = upload.json()["id"]
        # No wait here: the shutdown below runs while the job is in flight.

    with BrowserTestClient(app=client.app, cookies={COOKIE_NAME: token}) as fresh:
        document = wait_until_processed(fresh, document_id).json()

    assert document["status"] == "ready"
    assert document["chunk_count"] >= 1
