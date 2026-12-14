from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.timezone import to_ist
from app.models.work import Job, Task
from app.repositories.work import JobRepository, TaskEventRepository, TaskRepository
from app.services.documents.processor import process_document
from app.services.notifications.email import is_smtp_configured, send_email

logger = logging.getLogger("r_matrix.workers.job_runner")

settings = get_settings()

# A crashed worker waits this long before its loop starts again.
RESTART_DELAY_SECONDS = 60
# Shutdown lets a poll that is already running finish for this long before it
# cancels it. Cancelling a poll in the middle of a database command left an
# aiosqlite connection whose worker thread had stopped, and the event loop then
# waited forever for that connection to close (a hung process exit).
SHUTDOWN_WAIT_SECONDS = 5.0
# A job still "running" after this long cannot belong to a live process.
STALE_RUNNING_MINUTES = 10
REMINDER_SUBJECT_PREFIX = "R Matrix reminder"
DEV_ONLY_PREFIX = "[DEV ONLY]"

JobHandler = Callable[[AsyncSession, dict[str, Any]], Awaitable[None]]


async def send_reminder_job(session: AsyncSession, payload: dict[str, Any]) -> None:
    """Deliver one task reminder, or skip it when it is no longer wanted.

    The task row is re-read here rather than trusted from the payload, so a job
    queued before an edit can never remind about stale state.
    """
    try:
        task_id = int(payload["task_id"])
        owner_id = int(payload["owner_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("send_reminder payload is incomplete.") from exc

    task = await session.get(Task, task_id)
    if task is None or task.deleted_at is not None or task.owner_id != owner_id:
        logger.info("Reminder skipped: task unavailable")
        return
    if task.status == "completed" or task.reminder_sent:
        logger.info("Reminder skipped: task no longer pending")
        return

    due_string = to_ist(task.due_at_utc) or "soon"
    reminder_text = f"R Matrix reminder: '{task.title}' is due {due_string}"

    recipient = settings.reminder_email.strip()
    if is_smtp_configured() and recipient:
        delivered = await send_email(
            recipient,
            f"{REMINDER_SUBJECT_PREFIX}: {task.title}",
            reminder_text,
        )
        if not delivered:
            # Leave the task unmarked and let the job retry with backoff.
            raise RuntimeError("Reminder email could not be delivered.")
        note = "Reminder emailed."
    else:
        # No SMTP: the milestone's explicit development behaviour.
        logger.info("%s Reminder would send: %s", DEV_ONLY_PREFIX, reminder_text)
        note = "Reminder logged (SMTP not configured)."

    await TaskRepository().mark_reminder_sent(session, task)
    await TaskEventRepository().record(
        session,
        task_id=task.id,
        owner_id=task.owner_id,
        event_type="reminder_sent",
        note=note,
    )
    await session.commit()


async def process_document_job(session: AsyncSession, payload: dict[str, Any]) -> None:
    """Run the document pipeline for one uploaded file.

    The job row is the durable record, so an upload never waits for extraction.
    process_document() records the real outcome on the document; raising here
    also records it on the job, which is what the owner sees in the job list.
    """
    try:
        document_id = int(payload["document_id"])
        owner_id = int(payload["owner_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("process_document payload is incomplete.") from exc

    if not await process_document(document_id, owner_id, session):
        raise RuntimeError("Document processing did not finish.")


# Handlers are looked up by job_type; an unregistered type fails loudly.
HANDLERS: dict[str, JobHandler] = {
    "send_reminder": send_reminder_job,
    "process_document": process_document_job,
}


async def recover_stale_jobs(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    older_than_minutes: int = STALE_RUNNING_MINUTES,
) -> int:
    """Queue again every job a crashed process left ``running``.

    Called once at startup. Never raises: a database problem must not stop the
    server from starting, and the next restart tries again.
    """
    try:
        async with session_factory() as session:
            recovered = await JobRepository().reset_stale_running(
                session, older_than_minutes=older_than_minutes
            )
            await session.commit()
    except Exception as exc:  # noqa: BLE001 - startup must never fail here
        logger.error("Stale job recovery failed (%s)", type(exc).__name__)
        return 0

    if recovered:
        logger.warning(
            "Re-queued %s job(s) left running by a previous process.", recovered
        )
    return recovered


class JobWorker:
    """Polls the ``jobs`` table and runs due jobs.

    Durability lives in the database, not in this object: nothing is held in
    memory between polls, so stopping or restarting the process loses no work.
    A job found ``running`` after a crash is put back to ``pending`` at startup
    once it is older than STALE_RUNNING_MINUTES.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        handlers: dict[str, JobHandler] | None = None,
        poll_interval_seconds: int | None = None,
        batch_size: int | None = None,
    ) -> None:
        self._session_factory = session_factory
        self.handlers = dict(HANDLERS if handlers is None else handlers)
        self.poll_interval_seconds = int(
            poll_interval_seconds or settings.job_poll_interval_seconds
        )
        self.batch_size = int(batch_size or settings.job_batch_size)
        self._scheduler: Any = None
        self._fallback_task: asyncio.Task | None = None
        self._kick_task: asyncio.Task | None = None
        self._running = False

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> None:
        """Begin polling. Falls back to an asyncio loop if APScheduler fails."""
        if self._running:
            return
        self._running = True
        try:
            from apscheduler.schedulers.asyncio import AsyncIOScheduler
            from apscheduler.triggers.interval import IntervalTrigger

            scheduler = AsyncIOScheduler(timezone="UTC")
            scheduler.add_job(
                self.run_once,
                IntervalTrigger(seconds=self.poll_interval_seconds),
                id="job-worker-poll",
                max_instances=1,
                coalesce=True,
                replace_existing=True,
            )
            scheduler.start()
            self._scheduler = scheduler
            logger.info(
                "Job worker started: poll_interval_seconds=%s",
                self.poll_interval_seconds,
            )
        except Exception as exc:  # noqa: BLE001 - never block startup
            logger.error(
                "Job worker scheduler unavailable (%s); using asyncio loop",
                type(exc).__name__,
            )
            self._fallback_task = asyncio.create_task(self._loop_forever())

    async def stop(self) -> None:
        """Stop polling; pending jobs stay in the database untouched.

        An in-flight kick poll is allowed to finish (up to
        ``SHUTDOWN_WAIT_SECONDS``) before it is cancelled, so no database
        command is abandoned half-way through.
        """
        self._running = False
        if self._scheduler is not None:
            try:
                self._scheduler.shutdown(wait=False)
            except Exception as exc:  # noqa: BLE001 - shutdown must not raise
                logger.warning(
                    "Job worker scheduler did not shut down cleanly (%s)",
                    type(exc).__name__,
                )
            self._scheduler = None
        if self._fallback_task is not None:
            self._fallback_task.cancel()
            self._fallback_task = None
        if self._kick_task is not None:
            kick, self._kick_task = self._kick_task, None
            if not kick.done():
                _done, pending = await asyncio.wait(
                    {kick}, timeout=SHUTDOWN_WAIT_SECONDS
                )
                for still_running in pending:
                    still_running.cancel()
        logger.info("Job worker stopped.")

    def kick(self) -> None:
        """Poll once now instead of waiting for the next interval.

        Called right after a job is queued so its handler starts within about a
        second. The row stays in the table, so a lost kick only delays the work
        until the next poll; it never loses it.
        """
        if not self._running or self._kick_task is not None:
            return
        try:
            self._kick_task = asyncio.get_running_loop().create_task(
                self._kick_once()
            )
        except RuntimeError:  # no running loop: the interval poll will do it
            self._kick_task = None
            return
        self._kick_task.add_done_callback(self._clear_kick)

    async def _kick_once(self) -> None:
        try:
            await self.run_once()
        except Exception as exc:  # noqa: BLE001 - the next poll retries
            logger.warning("Kicked job poll failed (%s)", type(exc).__name__)

    def _clear_kick(self, _task: asyncio.Task) -> None:
        self._kick_task = None

    async def _loop_forever(self) -> None:
        """Fallback loop: poll every interval, back off 60s after a crash."""
        delay = float(self.poll_interval_seconds)
        while self._running:
            try:
                await asyncio.sleep(delay)
                if not self._running:
                    break
                await self.run_once()
                delay = float(self.poll_interval_seconds)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - keep the worker alive
                logger.error(
                    "Job worker crashed (%s); restarting in %ss",
                    type(exc).__name__,
                    RESTART_DELAY_SECONDS,
                )
                delay = float(RESTART_DELAY_SECONDS)

    # -- polling -----------------------------------------------------------

    async def run_once(self) -> int:
        """Process every due job once; returns how many ran. Never raises."""
        processed = 0
        try:
            async with self._session_factory() as session:
                jobs = await JobRepository().get_pending(session, limit=self.batch_size)
                job_ids = [job.id for job in jobs]
        except Exception as exc:  # noqa: BLE001 - a failed poll is not fatal
            logger.error("Job poll failed (%s)", type(exc).__name__)
            return 0

        for job_id in job_ids:
            if await self._process(job_id):
                processed += 1
        return processed

    async def _process(self, job_id: int) -> bool:
        repository = JobRepository()

        async with self._session_factory() as session:
            job = await session.get(Job, job_id)
            if job is None or job.status != "pending":
                return False
            await repository.claim(session, job)
            await session.commit()
            job_type = job.job_type
            raw_payload = job.payload

        handler = self.handlers.get(job_type)
        if handler is None:
            await self._fail(job_id, f"No handler registered for job type {job_type}.")
            return False

        try:
            payload = json.loads(raw_payload or "{}")
            if not isinstance(payload, dict):
                raise ValueError("Job payload is not an object.")
            async with self._session_factory() as handler_session:
                await handler(handler_session, payload)
        except Exception as exc:  # noqa: BLE001 - recorded on the job row
            # Type and message only; payload content is never logged.
            await self._fail(job_id, f"{type(exc).__name__}: {exc}")
            logger.warning("Job failed: id=%s type=%s", job_id, job_type)
            return False

        async with self._session_factory() as session:
            job = await session.get(Job, job_id)
            if job is None:
                return False
            await repository.complete(session, job)
            await session.commit()
        return True

    async def _fail(self, job_id: int, error: str) -> None:
        repository = JobRepository()
        try:
            async with self._session_factory() as session:
                job = await session.get(Job, job_id)
                if job is None:
                    return
                await repository.fail(session, job, error)
                await session.commit()
        except Exception as exc:  # noqa: BLE001 - never crash the worker
            logger.error("Job failure could not be recorded (%s)", type(exc).__name__)
