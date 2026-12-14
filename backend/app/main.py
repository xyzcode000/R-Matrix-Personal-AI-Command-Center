from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.v1.agents import router as agents_router
from app.api.v1.auth import router as auth_router
from app.api.v1.chat import conversation_router, quick_router
from app.api.v1.dev import install_dev_session_routes
from app.api.v1.documents import router as documents_router
from app.api.v1.memory import router as memory_router
from app.api.v1.research import router as research_router
from app.api.v1.system import router as system_router
from app.api.v1.telegram import router as telegram_router
from app.api.v1.work import router as work_router
from app.core.browser_security import add_browser_security
from app.core.config import get_settings
from app.core.dev_session import (
    dev_auto_session_is_enabled,
    ensure_dev_auto_session_settings,
    log_dev_auto_session_warning,
)
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.db import async_session_factory, dispose_engine, get_session_factory
from app.services.ai.ollama_provider import OllamaProvider
from app.workers.job_runner import JobWorker, recover_stale_jobs

settings = get_settings()
# A dev session outside development, or off loopback, stops the app here rather
# than serving an unauthenticated path on a network interface.
ensure_dev_auto_session_settings(settings)
configure_logging(settings.app_env)
logger = logging.getLogger("r_matrix")

VERSION = "0.1.0"


def _worker_session_factory():
    """The session factory the job worker should use.

    Tests replace ``get_session_factory`` through dependency overrides, so the
    worker must resolve it the same way instead of binding the global factory:
    otherwise it would poll the real database during a test run.
    """
    override = app.dependency_overrides.get(get_session_factory)
    if override is not None:
        return override()
    return get_session_factory()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        f"R Matrix starting — env={settings.app_env} "
        f"version={VERSION}"
    )
    log_dev_auto_session_warning(settings)
    # The queue is the jobs table, so starting or stopping this worker never
    # loses queued work: a restart finds the same pending rows.
    session_factory = _worker_session_factory()
    # A job left "running" by a crash is queued again instead of staying stuck.
    await recover_stale_jobs(session_factory)
    worker = JobWorker(session_factory)
    worker.start()
    # Routes queue durable work and then kick this worker once, so a document
    # starts processing within about a second of the upload returning.
    app.state.job_worker = worker
    # Loads both models into memory without delaying startup.
    warm_up = asyncio.create_task(_warm_up_models())
    try:
        yield
    finally:
        # Awaited: an in-flight poll finishes before the loop closes.
        await worker.stop()
        if not warm_up.done():
            warm_up.cancel()
        # No database connection may outlive this loop.
        await dispose_engine()
        logger.info("R Matrix shutting down cleanly.")


async def _warm_up_models() -> None:
    """Warm-up task: never raises, never blocks the server from serving."""
    if not settings.ollama_warm_up_on_startup:
        logger.info("Ollama warm-up is disabled by configuration.")
        return
    try:
        await OllamaProvider().warm_up()
    except Exception as exc:  # noqa: BLE001 - startup must never fail here
        logger.warning("Ollama warm-up skipped (%s)", type(exc).__name__)


app = FastAPI(
    title="R Matrix Personal AI Command Center",
    version=VERSION,
    description="Private, owner-controlled personal AI command center.",
    docs_url="/docs" if settings.app_env != "production" else None,
    redoc_url=None,
    lifespan=lifespan,
)

register_error_handlers(app)
# CORS, CSRF and the browser hardening headers. A wildcard ALLOWED_ORIGINS
# raises here, so an unsafe configuration stops the server from starting.
add_browser_security(app, settings)
app.include_router(auth_router)
app.include_router(conversation_router)
app.include_router(quick_router)
app.include_router(memory_router)
app.include_router(documents_router)
app.include_router(research_router)
app.include_router(work_router)
app.include_router(agents_router)
app.include_router(system_router)
app.include_router(telegram_router)
# The development session exists only when it is switched on: with the flag off
# there is no such path at all and it answers 404.
install_dev_session_routes(app)


@app.get("/health", include_in_schema=False)
async def health_simple():
    return JSONResponse({
        "status": "ok",
        "version": VERSION,
        "environment": settings.app_env,
    })


async def _database_status() -> str:
    """Cheap liveness probe; never raises."""
    try:
        async with async_session_factory() as session:
            await session.execute(text("SELECT 1"))
        return "connected"
    except Exception as exc:  # noqa: BLE001 - health must never fail
        logger.warning(
            "Health check: database unavailable (%s)", exc.__class__.__name__
        )
        return "unavailable"


async def _ollama_status() -> dict:
    """Report Ollama reachability. Health must never 500 because of Ollama."""
    provider = OllamaProvider()
    try:
        availability = await provider.check_availability()
    except Exception:  # noqa: BLE001 - health must never fail
        availability = {"available": False, "models": []}

    ready = False
    if availability.get("available"):
        try:
            ready = await provider.check_model_available(provider.default_model)
        except Exception:  # noqa: BLE001
            ready = False

    return {
        "available": bool(availability.get("available")),
        "models": availability.get("models") or [],
        "default_model": provider.default_model,
        "default_model_ready": ready,
    }


@app.get("/api/v1/health")
async def health_detailed():
    return JSONResponse({
        "status": "ok",
        "version": VERSION,
        "environment": settings.app_env,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "database": await _database_status(),
        "ollama": await _ollama_status(),
        # Configuration only: reporting this never calls the provider.
        "research": {
            "provider": "tavily",
            "configured": bool(settings.tavily_api_key.strip()),
        },
        # True only when sign-in is actually skipped (flag, environment and
        # loopback host all agree), so the frontend can show an honest banner.
        "dev_auto_session": dev_auto_session_is_enabled(settings),
    })
