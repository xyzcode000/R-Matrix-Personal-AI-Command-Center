from __future__ import annotations

import asyncio
import logging

import httpx
import pytest
from sqlalchemy import select

from app.core.security import hash_otp
from app.models import OTPChallenge, OwnerProfile, ResearchQuery, ResearchResult
from app.repositories.auth import OwnerProfileRepository
from app.repositories.research import (
    ResearchQueryRepository,
    ResearchResultRepository,
)
from app.services.research import provider as provider_module
from app.services.research.provider import (
    ResearchFailedError,
    ResearchNotConfiguredError,
    ResearchProvider,
    SearchResult,
    TavilyProvider,
    _normalise,
    get_provider,
)
from app.services.research.service import run_research

TEST_USERNAME = "owner"
TEST_PASSWORD = "test-owner-password-2026"
OTP_CODE = "135790"

RESEARCH_URL = "/api/v1/research"
SEARCH_URL = f"{RESEARCH_URL}/search"
STATUS_URL = f"{RESEARCH_URL}/status"

BLOCKED_MESSAGE = (
    "Web research is not configured. Set TAVILY_API_KEY in .env to enable it."
)

RESULTS = [
    SearchResult(
        title="FastAPI documentation",
        url="https://www.fastapi.tiangolo.com/tutorial/",
        snippet="FastAPI is a modern, fast web framework for building APIs.",
        score=0.93,
        content="Full page text about FastAPI.",
        published_date="2026-01-02",
    ),
    SearchResult(
        title="Ollama models",
        url="https://ollama.com/library",
        snippet="Run large language models locally with Ollama.",
        score=0.81,
    ),
]


class FakeProvider(ResearchProvider):
    """A deterministic stand-in for Tavily that also records its calls."""

    name = "fake"

    def __init__(
        self,
        results: list[SearchResult] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.results = RESULTS if results is None else results
        self.error = error
        self.calls: list[dict] = []

    def is_configured(self) -> bool:
        return True

    async def search(
        self,
        query: str,
        max_results: int = 5,
        search_depth: str = "basic",
        include_content: bool = False,
    ) -> list[SearchResult]:
        self.calls.append(
            {
                "query": query,
                "max_results": max_results,
                "search_depth": search_depth,
                "include_content": include_content,
            }
        )
        if self.error is not None:
            raise self.error
        return self.results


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


def _make_query(owner_id: int, query: str = "local llm stacks", **overrides):
    values = {
        "owner_id": owner_id,
        "query": query,
        "provider": "tavily",
        "status": "running",
        "max_results": 5,
        "search_depth": "basic",
        "include_content": False,
    }
    values.update(overrides)
    return ResearchQuery(**values)


def _make_result(query_id: int, owner_id: int, position: int = 1, **overrides):
    values = {
        "query_id": query_id,
        "owner_id": owner_id,
        "position": position,
        "title": f"Result {position}",
        "url": f"https://example.com/{position}",
        "domain": "example.com",
        "snippet": f"Snippet {position}",
        "content": None,
        "score": 0.5,
        "published_date": None,
    }
    values.update(overrides)
    return ResearchResult(**values)


def _mock_transport(handler) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


# ------------------------------------------------------------- NORMALISING


def test_search_result_domain_strips_www() -> None:
    result = SearchResult(
        title="Example", url="https://www.example.com/a/b?c=1", snippet="", score=0.0
    )

    assert result.domain == "example.com"


def test_search_result_domain_empty_for_unparsable_url() -> None:
    result = SearchResult(title="Bad", url="not a url", snippet="", score=0.0)

    assert result.domain == ""


def test_normalise_skips_entries_without_url() -> None:
    rows = [
        {"title": "No url here", "content": "text"},
        {"title": "Kept", "url": "https://example.com", "content": "text"},
    ]

    assert [row.title for row in _normalise(rows)] == ["Kept"]


def test_normalise_skips_non_dict_entries() -> None:
    rows = ["a string", 42, {"title": "Kept", "url": "https://example.com"}]

    assert len(_normalise(rows)) == 1


def test_normalise_collapses_whitespace_and_limits_title() -> None:
    rows = [
        {
            "title": "  FastAPI   docs \n tutorial  ",
            "url": "https://example.com",
            "content": "line one\n\nline   two",
        }
    ]

    result = _normalise(rows)[0]

    assert result.title == "FastAPI docs tutorial"
    assert result.snippet == "line one line two"


def test_normalise_defaults_title_to_url() -> None:
    result = _normalise([{"url": "https://example.com/page"}])[0]

    assert result.title == "https://example.com/page"


def test_normalise_handles_unparsable_score() -> None:
    result = _normalise(
        [{"url": "https://example.com", "score": "not-a-number"}]
    )[0]

    assert result.score == 0.0


def test_normalise_returns_empty_for_non_list_payload() -> None:
    assert _normalise({"results": []}) == []


def test_normalise_keeps_raw_content_when_present() -> None:
    result = _normalise(
        [{"url": "https://example.com", "raw_content": "Full\npage\ttext"}]
    )[0]

    assert result.content == "Full page text"


def test_normalise_omits_content_without_raw_content() -> None:
    assert _normalise([{"url": "https://example.com"}])[0].content is None


# ---------------------------------------------------------------- TAVILY


def test_tavily_is_not_configured_without_key() -> None:
    assert TavilyProvider(api_key="").is_configured() is False
    assert TavilyProvider(api_key="tvly-test").is_configured() is True


async def test_tavily_search_without_key_raises_not_configured() -> None:
    provider = TavilyProvider(api_key="")

    with pytest.raises(ResearchNotConfiguredError) as error:
        await provider.search("anything")

    # Not configured is a known state, not a server fault.
    assert error.value.status_code == 200
    assert error.value.code == "research_not_configured"
    assert error.value.message == BLOCKED_MESSAGE


def test_get_provider_raises_when_key_is_empty(monkeypatch) -> None:
    monkeypatch.setattr(provider_module.settings, "tavily_api_key", "")

    with pytest.raises(ResearchNotConfiguredError):
        get_provider()


def test_get_provider_returns_tavily_when_key_is_set(monkeypatch) -> None:
    monkeypatch.setattr(provider_module.settings, "tavily_api_key", "tvly-test")

    provider = get_provider()

    assert isinstance(provider, TavilyProvider)
    assert provider.name == "tavily"


async def test_tavily_search_sends_bearer_header_and_payload() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        captured["body"] = request.read().decode()
        return httpx.Response(200, json={"results": []})

    provider = TavilyProvider(
        api_key="tvly-secret-key",
        base_url="https://api.tavily.test",
        transport=_mock_transport(handler),
    )

    await provider.search("local llm", max_results=3, search_depth="advanced")

    assert captured["url"] == "https://api.tavily.test/search"
    assert captured["auth"] == "Bearer tvly-secret-key"
    # The key never travels in the body, so it cannot leak through logs.
    assert "tvly-secret-key" not in captured["body"]
    assert '"max_results":3' in captured["body"]
    assert '"search_depth":"advanced"' in captured["body"]


async def test_tavily_search_clamps_max_results() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.read().decode()
        return httpx.Response(200, json={"results": []})

    provider = TavilyProvider(api_key="tvly-test", transport=_mock_transport(handler))
    await provider.search("query", max_results=999)

    assert '"max_results":10' in captured["body"]


async def test_tavily_search_falls_back_to_basic_depth() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.read().decode()
        return httpx.Response(200, json={"results": []})

    provider = TavilyProvider(api_key="tvly-test", transport=_mock_transport(handler))
    await provider.search("query", search_depth="turbo")

    assert '"search_depth":"basic"' in captured["body"]


async def test_tavily_search_normalises_results() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "FastAPI docs",
                        "url": "https://www.fastapi.tiangolo.com/",
                        "content": "FastAPI is a web framework.",
                        "score": 0.9,
                        "published_date": "2026-01-02",
                    }
                ]
            },
        )

    provider = TavilyProvider(api_key="tvly-test", transport=_mock_transport(handler))

    results = await provider.search("fastapi")

    assert len(results) == 1
    assert results[0].title == "FastAPI docs"
    assert results[0].domain == "fastapi.tiangolo.com"
    assert results[0].score == 0.9
    assert results[0].published_date == "2026-01-02"


async def test_tavily_search_requests_raw_content_when_asked() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.read().decode()
        return httpx.Response(
            200,
            json={
                "results": [
                    {"url": "https://example.com", "raw_content": "Full text"}
                ]
            },
        )

    provider = TavilyProvider(api_key="tvly-test", transport=_mock_transport(handler))

    results = await provider.search("query", include_content=True)

    assert '"include_raw_content":true' in captured["body"]
    assert results[0].content == "Full text"


async def test_tavily_search_does_not_request_content_by_default() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.read().decode()
        return httpx.Response(200, json={"results": []})

    provider = TavilyProvider(api_key="tvly-test", transport=_mock_transport(handler))
    await provider.search("query")

    assert '"include_raw_content":false' in captured["body"]


@pytest.mark.parametrize("status_code", [401, 403])
async def test_tavily_search_rejected_key_raises_research_failed(
    status_code: int,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"detail": "unauthorized"})

    provider = TavilyProvider(api_key="tvly-test", transport=_mock_transport(handler))

    with pytest.raises(ResearchFailedError) as error:
        await provider.search("query")

    assert error.value.status_code == 502
    assert error.value.code == "research_failed"
    assert "API key" in error.value.message


async def test_tavily_search_rate_limited_raises_research_failed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"detail": "slow down"})

    provider = TavilyProvider(api_key="tvly-test", transport=_mock_transport(handler))

    with pytest.raises(ResearchFailedError) as error:
        await provider.search("query")

    assert "rate limited" in error.value.message


async def test_tavily_search_server_error_raises_research_failed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    provider = TavilyProvider(api_key="tvly-test", transport=_mock_transport(handler))

    with pytest.raises(ResearchFailedError):
        await provider.search("query")


async def test_tavily_search_invalid_json_raises_research_failed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>not json</html>")

    provider = TavilyProvider(api_key="tvly-test", transport=_mock_transport(handler))

    with pytest.raises(ResearchFailedError) as error:
        await provider.search("query")

    assert "unreadable" in error.value.message


async def test_tavily_search_non_object_payload_raises_research_failed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=["unexpected"])

    provider = TavilyProvider(api_key="tvly-test", transport=_mock_transport(handler))

    with pytest.raises(ResearchFailedError):
        await provider.search("query")


async def test_tavily_search_error_field_raises_research_failed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": "bad request"})

    provider = TavilyProvider(api_key="tvly-test", transport=_mock_transport(handler))

    with pytest.raises(ResearchFailedError):
        await provider.search("query")


async def test_tavily_search_timeout_raises_research_failed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    provider = TavilyProvider(api_key="tvly-test", transport=_mock_transport(handler))

    with pytest.raises(ResearchFailedError) as error:
        await provider.search("query")

    assert "timed out" in error.value.message


async def test_tavily_search_connection_error_raises_research_failed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    provider = TavilyProvider(api_key="tvly-test", transport=_mock_transport(handler))

    with pytest.raises(ResearchFailedError) as error:
        await provider.search("query")

    assert "not reachable" in error.value.message


async def test_tavily_search_without_results_key_returns_empty() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"query": "anything"})

    provider = TavilyProvider(api_key="tvly-test", transport=_mock_transport(handler))

    assert await provider.search("query") == []


# ------------------------------------------------------------ REPOSITORIES


async def test_query_created_and_retrieved(session_factory, owner) -> None:
    async with session_factory() as session:
        record = _make_query(owner.id)
        await ResearchQueryRepository().create(session, record)
        await session.commit()

        stored = await ResearchQueryRepository().get_by_id_and_owner(
            session, record.id, owner.id
        )

    assert stored is not None
    assert stored.query == "local llm stacks"
    assert stored.provider == "tavily"


async def test_get_by_owner_orders_newest_first(session_factory, owner) -> None:
    async with session_factory() as session:
        repository = ResearchQueryRepository()
        first = await repository.create(session, _make_query(owner.id, "first query"))
        second = await repository.create(session, _make_query(owner.id, "second query"))
        await session.commit()

        rows = await repository.get_by_owner(session, owner.id)

    assert [row.id for row in rows] == [second.id, first.id]


async def test_get_by_owner_filters_by_status(session_factory, owner) -> None:
    async with session_factory() as session:
        repository = ResearchQueryRepository()
        await repository.create(
            session, _make_query(owner.id, "done", status="completed")
        )
        failed = await repository.create(
            session, _make_query(owner.id, "bad", status="failed")
        )
        await session.commit()

        rows = await repository.get_by_owner(session, owner.id, status="failed")

    assert [row.id for row in rows] == [failed.id]


async def test_get_by_owner_excludes_other_owners(session_factory, owner) -> None:
    async with session_factory() as session:
        other = await OwnerProfileRepository().create(
            session, OwnerProfile(display_name="Other Owner")
        )
        repository = ResearchQueryRepository()
        mine = await repository.create(session, _make_query(owner.id, "mine"))
        await repository.create(session, _make_query(other.id, "theirs"))
        await session.commit()

        rows = await repository.get_by_owner(session, owner.id)
        stolen = await repository.get_by_id_and_owner(session, mine.id, other.id)

    assert [row.id for row in rows] == [mine.id]
    assert stolen is None


async def test_mark_completed_sets_count_and_duration(session_factory, owner) -> None:
    async with session_factory() as session:
        repository = ResearchQueryRepository()
        record = await repository.create(session, _make_query(owner.id))
        await repository.mark_completed(session, record, result_count=3, duration_ms=420)
        await session.commit()

        stored = await repository.get_by_id(session, record.id)

    assert stored.status == "completed"
    assert stored.result_count == 3
    assert stored.duration_ms == 420
    assert stored.error_message is None


async def test_mark_failed_sets_error_without_results(session_factory, owner) -> None:
    async with session_factory() as session:
        repository = ResearchQueryRepository()
        record = await repository.create(session, _make_query(owner.id))
        await repository.mark_failed(
            session, record, "The research provider timed out.", duration_ms=15
        )
        await session.commit()

        stored = await repository.get_by_id(session, record.id)

    assert stored.status == "failed"
    assert stored.result_count == 0
    assert stored.error_message == "The research provider timed out."


async def test_results_returned_in_position_order(session_factory, owner) -> None:
    async with session_factory() as session:
        query = await ResearchQueryRepository().create(
            session, _make_query(owner.id)
        )
        repository = ResearchResultRepository()
        await repository.create(session, _make_result(query.id, owner.id, 2))
        await repository.create(session, _make_result(query.id, owner.id, 1))
        await session.commit()

        rows = await repository.get_by_query(session, query.id)

    assert [row.position for row in rows] == [1, 2]


async def test_delete_by_query_removes_only_that_runs_results(
    session_factory, owner
) -> None:
    async with session_factory() as session:
        queries = ResearchQueryRepository()
        first = await queries.create(session, _make_query(owner.id, "first"))
        second = await queries.create(session, _make_query(owner.id, "second"))
        results = ResearchResultRepository()
        await results.create(session, _make_result(first.id, owner.id, 1))
        await results.create(session, _make_result(second.id, owner.id, 1))
        await session.commit()

        deleted = await results.delete_by_query(session, first.id)
        await session.commit()

        remaining = await results.get_by_query(session, second.id)

    assert deleted == 1
    assert len(remaining) == 1


# ---------------------------------------------------------------- SERVICE


async def test_run_research_persists_results_and_citations(
    session_factory, owner
) -> None:
    provider = FakeProvider()

    async with session_factory() as session:
        payload = await run_research(owner.id, "fastapi docs", session, provider=provider)

    assert payload["status"] == "completed"
    assert payload["result_count"] == 2
    assert payload["provider"] == "fake"
    assert payload["duration_ms"] is not None
    assert [row["position"] for row in payload["results"]] == [1, 2]
    assert payload["results"][0]["title"] == "FastAPI documentation"
    assert payload["results"][0]["domain"] == "fastapi.tiangolo.com"
    assert payload["citations"][0].endswith("/tutorial/")
    assert payload["citations"][0].startswith("[1] FastAPI documentation — https")


async def test_run_research_persists_rows_owner_scoped(session_factory, owner) -> None:
    provider = FakeProvider()

    async with session_factory() as session:
        payload = await run_research(owner.id, "fastapi docs", session, provider=provider)

        stored_results = await ResearchResultRepository().get_by_query(
            session, payload["id"]
        )

    assert len(stored_results) == 2
    assert all(row.owner_id == owner.id for row in stored_results)
    assert stored_results[0].snippet.startswith("FastAPI is a modern")


async def test_run_research_zero_results_is_completed(session_factory, owner) -> None:
    provider = FakeProvider(results=[])

    async with session_factory() as session:
        payload = await run_research(owner.id, "no matches", session, provider=provider)

    assert payload["status"] == "completed"
    assert payload["result_count"] == 0
    assert payload["results"] == []
    assert payload["citations"] == []


async def test_run_research_marks_failed_and_reraises(session_factory, owner) -> None:
    provider = FakeProvider(error=ResearchFailedError("The research provider timed out."))

    async with session_factory() as session:
        with pytest.raises(ResearchFailedError):
            await run_research(owner.id, "timeout run", session, provider=provider)

    async with session_factory() as session:
        rows = await ResearchQueryRepository().get_by_owner(session, owner.id)

    assert len(rows) == 1
    assert rows[0].status == "failed"
    assert rows[0].result_count == 0
    assert rows[0].error_message == "The research provider timed out."


async def test_run_research_wraps_unexpected_error(session_factory, owner) -> None:
    provider = FakeProvider(error=RuntimeError("kaboom"))

    async with session_factory() as session:
        with pytest.raises(ResearchFailedError) as error:
            await run_research(owner.id, "odd failure", session, provider=provider)

        rows = await ResearchQueryRepository().get_by_owner(session, owner.id)

    assert error.value.code == "research_failed"
    # The internal exception text never reaches the stored reason.
    assert "kaboom" not in rows[0].error_message


async def test_run_research_clamps_max_results(session_factory, owner) -> None:
    provider = FakeProvider()

    async with session_factory() as session:
        await run_research(
            owner.id, "clamped", session, max_results=500, provider=provider
        )

    assert provider.calls[0]["max_results"] == 10


async def test_run_research_writes_audit_without_query_text(
    session_factory, owner
) -> None:
    from app.models import AuditEvent

    provider = FakeProvider()
    secret_query = "zebraclassifiedquery"

    async with session_factory() as session:
        await run_research(owner.id, secret_query, session, provider=provider)

        result = await session.execute(
            select(AuditEvent).where(AuditEvent.action == "research_completed")
        )
        events = list(result.scalars().all())

    assert len(events) == 1
    assert events[0].detail == "results=2 provider=fake"
    assert secret_query not in (events[0].detail or "")


async def test_run_research_never_logs_query_text(
    session_factory, owner, caplog
) -> None:
    provider = FakeProvider()
    secret_query = "zebraclassifiedquery"

    with caplog.at_level(logging.DEBUG):
        async with session_factory() as session:
            await run_research(owner.id, secret_query, session, provider=provider)

    # Only the app's own loggers matter here; the DB driver logs bound SQL
    # parameters at DEBUG inside the test harness.
    app_messages = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name.startswith("r_matrix")
    )
    assert app_messages
    assert secret_query not in app_messages
    assert "FastAPI is a modern" not in app_messages


# ------------------------------------------------------------------ ROUTES


def test_unauthenticated_research_routes_return_401(client, owner) -> None:
    responses = [
        client.post(RESEARCH_URL, json={"query": "anything"}),
        client.post(SEARCH_URL, json={"query": "anything"}),
        client.get(RESEARCH_URL),
        client.get(STATUS_URL),
        client.get(f"{RESEARCH_URL}/1"),
        client.delete(f"{RESEARCH_URL}/1"),
    ]

    assert [response.status_code for response in responses] == [401] * len(responses)


def test_run_without_tavily_key_is_blocked_with_200(auth_client, monkeypatch) -> None:
    monkeypatch.setattr(provider_module.settings, "tavily_api_key", "")

    expected = {
        "success": False,
        "blocked": True,
        "results": [],
        "message": BLOCKED_MESSAGE,
    }

    # A missing key is not a server error, so both run routes answer 200.
    for url in (RESEARCH_URL, SEARCH_URL):
        response = auth_client.post(url, json={"query": "anything"})

        assert response.status_code == 200, response.text
        assert response.json() == expected

    status = auth_client.get(STATUS_URL)

    assert status.status_code == 200
    assert status.json() == {
        "configured": False,
        "provider": "tavily",
        "message": "Not configured — set TAVILY_API_KEY",
    }

    # Nothing half-finished is left in the history.
    assert auth_client.get(RESEARCH_URL).json() == []


def test_run_persists_and_returns_citations(auth_client, monkeypatch) -> None:
    from app.api.v1 import research as research_api

    monkeypatch.setattr(research_api, "get_provider", lambda: FakeProvider())
    monkeypatch.setattr(provider_module.settings, "tavily_api_key", "tvly-test")
    # With a key present the status route reports the ready state.
    assert auth_client.get(STATUS_URL).json() == {
        "configured": True,
        "provider": "tavily",
        "message": "Configured",
    }

    response = auth_client.post(
        RESEARCH_URL,
        json={"query": "fastapi docs", "max_results": 2, "search_depth": "advanced"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["result_count"] == 2
    assert body["search_depth"] == "advanced"
    assert body["citations"][0].startswith("[1]")
    assert body["results"][1]["url"] == "https://ollama.com/library"


def test_run_with_include_content_returns_page_text(auth_client, monkeypatch) -> None:
    from app.api.v1 import research as research_api

    monkeypatch.setattr(research_api, "get_provider", lambda: FakeProvider())

    body = auth_client.post(
        RESEARCH_URL, json={"query": "fastapi", "include_content": True}
    ).json()

    assert body["results"][0]["content"] == "Full page text about FastAPI."


def test_run_with_provider_failure_returns_502(auth_client, monkeypatch) -> None:
    from app.api.v1 import research as research_api

    provider = FakeProvider(error=ResearchFailedError("The research provider timed out."))
    monkeypatch.setattr(research_api, "get_provider", lambda: provider)

    response = auth_client.post(RESEARCH_URL, json={"query": "timeout run"})

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "research_failed"

    listed = auth_client.get(RESEARCH_URL).json()
    assert listed[0]["status"] == "failed"
    assert listed[0]["result_count"] == 0


def test_run_rejects_blank_query(auth_client, monkeypatch) -> None:
    from app.api.v1 import research as research_api

    monkeypatch.setattr(research_api, "get_provider", lambda: FakeProvider())

    response = auth_client.post(RESEARCH_URL, json={"query": "   "})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_run_rejects_unknown_search_depth(auth_client, monkeypatch) -> None:
    from app.api.v1 import research as research_api

    monkeypatch.setattr(research_api, "get_provider", lambda: FakeProvider())

    response = auth_client.post(
        RESEARCH_URL, json={"query": "valid query", "search_depth": "turbo"}
    )

    assert response.status_code == 422


def test_run_rejects_out_of_range_max_results(auth_client, monkeypatch) -> None:
    from app.api.v1 import research as research_api

    monkeypatch.setattr(research_api, "get_provider", lambda: FakeProvider())

    assert auth_client.post(
        RESEARCH_URL, json={"query": "valid query", "max_results": 0}
    ).status_code == 422
    assert auth_client.post(
        RESEARCH_URL, json={"query": "valid query", "max_results": 50}
    ).status_code == 422


def test_list_and_get_research(auth_client, monkeypatch) -> None:
    from app.api.v1 import research as research_api

    monkeypatch.setattr(research_api, "get_provider", lambda: FakeProvider())
    created = auth_client.post(RESEARCH_URL, json={"query": "listed run"}).json()

    listed = auth_client.get(RESEARCH_URL)
    detail = auth_client.get(f"{RESEARCH_URL}/{created['id']}")

    assert listed.status_code == 200
    assert created["id"] in [row["id"] for row in listed.json()]
    assert detail.status_code == 200
    assert detail.json()["query"] == "listed run"
    assert len(detail.json()["results"]) == 2
    assert detail.json()["citations"][1].startswith("[2]")


def test_get_missing_research_returns_404(auth_client) -> None:
    assert auth_client.get(f"{RESEARCH_URL}/424242").status_code == 404


def test_delete_research_removes_query_and_results(
    auth_client, monkeypatch, session_factory
) -> None:
    from app.api.v1 import research as research_api

    monkeypatch.setattr(research_api, "get_provider", lambda: FakeProvider())
    created = auth_client.post(RESEARCH_URL, json={"query": "removable run"}).json()

    response = auth_client.delete(f"{RESEARCH_URL}/{created['id']}")

    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert auth_client.get(f"{RESEARCH_URL}/{created['id']}").status_code == 404

    async def _counts() -> tuple[int, int]:
        async with session_factory() as session:
            return (
                await ResearchQueryRepository().count(session),
                await ResearchResultRepository().count(session),
            )

    assert asyncio.run(_counts()) == (0, 0)


def test_delete_missing_research_returns_404(auth_client) -> None:
    assert auth_client.delete(f"{RESEARCH_URL}/424242").status_code == 404


def test_other_owner_cannot_read_research(
    auth_client, monkeypatch, session_factory
) -> None:
    from app.api.v1 import research as research_api

    monkeypatch.setattr(research_api, "get_provider", lambda: FakeProvider())
    created = auth_client.post(RESEARCH_URL, json={"query": "private run"}).json()

    async def _other_query_id() -> int:
        async with session_factory() as session:
            other = await OwnerProfileRepository().create(
                session, OwnerProfile(display_name="Other Owner")
            )
            record = _make_query(other.id, "their run", status="completed")
            await ResearchQueryRepository().create(session, record)
            await session.commit()
            return record.id

    other_id = asyncio.run(_other_query_id())

    assert auth_client.get(f"{RESEARCH_URL}/{other_id}").status_code == 404
    assert auth_client.delete(f"{RESEARCH_URL}/{other_id}").status_code == 404
    assert auth_client.get(f"{RESEARCH_URL}/{created['id']}").status_code == 200


def test_health_reports_research_configuration(client) -> None:
    body = client.get("/api/v1/health").json()

    assert body["research"]["provider"] == "tavily"
    assert body["research"]["configured"] is False
