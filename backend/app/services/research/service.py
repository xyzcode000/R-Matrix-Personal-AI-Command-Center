from __future__ import annotations

import logging
import time

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import RMatrixError
from app.models.audit import AuditEvent
from app.models.research import ResearchQuery, ResearchResult
from app.repositories.audit import AuditEventRepository
from app.repositories.research import (
    ResearchQueryRepository,
    ResearchResultRepository,
)
from app.services.research.provider import (
    MAX_RESULTS_LIMIT,
    ResearchFailedError,
    ResearchProvider,
    get_provider,
)

logger = logging.getLogger("r_matrix.research.service")

DEFAULT_MAX_RESULTS = 5
CITATION_TEMPLATE = "[{position}] {title} — {url}"


def _iso(value) -> str | None:
    return f"{value.isoformat()}Z" if value is not None else None


def query_payload(record: ResearchQuery) -> dict:
    return {
        "id": record.id,
        "query": record.query,
        "provider": record.provider,
        "status": record.status,
        "result_count": record.result_count,
        "max_results": record.max_results,
        "search_depth": record.search_depth,
        "include_content": bool(record.include_content),
        "duration_ms": record.duration_ms,
        "error_message": record.error_message,
        "created_at": _iso(record.created_at),
    }


def result_payload(result: ResearchResult) -> dict:
    return {
        "position": result.position,
        "title": result.title,
        "url": result.url,
        "domain": result.domain,
        "snippet": result.snippet,
        "score": result.score,
        "published_date": result.published_date,
        "content": result.content,
        "citation": CITATION_TEMPLATE.format(
            position=result.position, title=result.title, url=result.url
        ),
    }


def detail_payload(
    record: ResearchQuery, results: list[ResearchResult]
) -> dict:
    payload = query_payload(record)
    payload["results"] = [result_payload(row) for row in results]
    payload["citations"] = [row["citation"] for row in payload["results"]]
    return payload


def _failure_message(exc: Exception) -> str:
    """A safe, provider-side reason; deliberately no query text."""
    if isinstance(exc, RMatrixError):
        return exc.message
    return "Provider request failed."


async def _write_audit(
    db_session: AsyncSession,
    owner_id: int,
    query_id: int,
    action: str,
    detail: str,
) -> None:
    """Audit in its own transaction; a logging failure never fails the run."""
    try:
        await AuditEventRepository().create(
            db_session,
            AuditEvent(
                actor=f"owner:{owner_id}",
                action=action,
                resource=f"research:{query_id}",
                outcome="success" if action == "research_completed" else "failure",
                detail=detail,
            ),
        )
        await db_session.commit()
    except Exception:  # noqa: BLE001 - never fail a completed run
        await db_session.rollback()
        logger.warning("Audit event could not be written: action=%s", action)


async def _store_results(
    db_session: AsyncSession,
    record: ResearchQuery,
    results: list,
) -> int:
    repository = ResearchResultRepository()
    for position, found in enumerate(results, start=1):
        await repository.create(
            db_session,
            ResearchResult(
                query_id=record.id,
                owner_id=record.owner_id,
                position=position,
                title=found.title[:500],
                url=found.url[:1000],
                domain=found.domain[:255],
                snippet=found.snippet,
                content=found.content,
                score=found.score,
                published_date=found.published_date,
            ),
        )
    return len(results)


async def run_research(
    owner_id: int,
    query: str,
    db_session: AsyncSession,
    *,
    max_results: int = DEFAULT_MAX_RESULTS,
    search_depth: str = "basic",
    include_content: bool = False,
    provider: ResearchProvider | None = None,
) -> dict:
    """Run one search, persist it with its citations, and report the outcome.

    A provider failure marks the stored query ``failed`` and re-raises, so the
    owner keeps a truthful history instead of a silently empty result set.
    """
    provider = provider or get_provider()
    max_results = max(1, min(int(max_results), MAX_RESULTS_LIMIT))

    queries = ResearchQueryRepository()
    record = ResearchQuery(
        owner_id=owner_id,
        query=query,
        provider=provider.name,
        status="running",
        max_results=max_results,
        search_depth=search_depth,
        include_content=include_content,
    )
    await queries.create(db_session, record)
    await db_session.commit()

    started = time.perf_counter()
    try:
        found = await provider.search(
            query,
            max_results=max_results,
            search_depth=search_depth,
            include_content=include_content,
        )
    except Exception as exc:  # noqa: BLE001 - recorded, then re-raised
        duration_ms = int((time.perf_counter() - started) * 1000)
        await queries.mark_failed(
            db_session, record, _failure_message(exc), duration_ms
        )
        await db_session.commit()
        await _write_audit(
            db_session,
            owner_id,
            record.id,
            "research_failed",
            f"provider={provider.name}",
        )
        logger.warning(
            "Research run failed: provider=%s error=%s query_id=%s",
            provider.name,
            type(exc).__name__,
            record.id,
        )
        if isinstance(exc, RMatrixError):
            raise
        raise ResearchFailedError() from exc

    count = await _store_results(db_session, record, found)
    duration_ms = int((time.perf_counter() - started) * 1000)
    await queries.mark_completed(db_session, record, count, duration_ms)
    await db_session.commit()

    await _write_audit(
        db_session,
        owner_id,
        record.id,
        "research_completed",
        f"results={count} provider={provider.name}",
    )
    logger.info(
        "Research completed: provider=%s results=%s duration_ms=%s",
        provider.name,
        count,
        duration_ms,
    )

    stored = await ResearchResultRepository().get_by_query(db_session, record.id)
    return detail_payload(record, stored)
