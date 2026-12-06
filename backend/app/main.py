from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.v1.auth import router as auth_router
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.db import async_session_factory

settings = get_settings()
configure_logging(settings.app_env)
logger = logging.getLogger("r_matrix")

VERSION = "0.1.0"


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        f"R Matrix starting — env={settings.app_env} "
        f"version={VERSION}"
    )
    yield
    logger.info("R Matrix shutting down cleanly.")


app = FastAPI(
    title="R Matrix Personal AI Command Center",
    version=VERSION,
    description="Private, owner-controlled personal AI command center.",
    docs_url="/docs" if settings.app_env != "production" else None,
    redoc_url=None,
    lifespan=lifespan,
)

register_error_handlers(app)
app.include_router(auth_router)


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


@app.get("/api/v1/health")
async def health_detailed():
    return JSONResponse({
        "status": "ok",
        "version": VERSION,
        "environment": settings.app_env,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "database": await _database_status(),
    })
