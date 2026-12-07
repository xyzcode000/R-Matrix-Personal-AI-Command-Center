from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from app.core.config import get_settings
from app.core.errors import RMatrixError

logger = logging.getLogger("r_matrix.research.provider")

settings = get_settings()

DEFAULT_TIMEOUT_SECONDS = 20.0
MAX_RESULTS_LIMIT = 10
SNIPPET_MAX_CHARS = 4000
CONTENT_MAX_CHARS = 20000
SEARCH_DEPTHS = ("basic", "advanced")

NOT_CONFIGURED_MESSAGE = (
    "Web research is not configured. Set TAVILY_API_KEY in .env to enable it."
)


class ResearchNotConfiguredError(RMatrixError):
    """No research provider has credentials. Expected, not a crash.

    A missing key is a known, honest state rather than a server fault, so it
    carries 200 and is turned into a ``blocked`` payload by the routes: the
    client can then say "research not set up" instead of "something broke".
    """

    code = "research_not_configured"
    status_code = 200
    default_message = NOT_CONFIGURED_MESSAGE
    blocked = True


class ResearchFailedError(RMatrixError):
    """The provider was reachable but the search could not be completed."""

    code = "research_failed"
    status_code = 502
    default_message = "The research provider could not complete the request."


@dataclass(frozen=True)
class SearchResult:
    """One normalised web result, independent of the provider that made it."""

    title: str
    url: str
    snippet: str
    score: float
    content: str | None = None
    published_date: str | None = None

    @property
    def domain(self) -> str:
        try:
            host = urlparse(self.url).netloc.lower()
        except ValueError:
            return ""
        return host[4:] if host.startswith("www.") else host


class ResearchProvider(ABC):
    """The contract every search backend must satisfy."""

    name = "provider"

    @abstractmethod
    def is_configured(self) -> bool:
        """True when the provider has everything it needs to run."""

    @abstractmethod
    async def search(
        self,
        query: str,
        max_results: int = 5,
        search_depth: str = "basic",
        include_content: bool = False,
    ) -> list[SearchResult]:
        """Return ranked results, or raise ResearchFailedError."""


def _collapse(value: object) -> str:
    """Single-line, whitespace-collapsed text from a provider field."""
    if value is None:
        return ""
    return " ".join(str(value).split())


def _normalise(raw_results: object) -> list[SearchResult]:
    """Map a provider's result array onto SearchResult.

    Every malformed entry is skipped rather than failing the whole run: one
    odd result must not cost the owner the search.
    """
    if not isinstance(raw_results, list):
        return []

    results: list[SearchResult] = []
    for entry in raw_results:
        if not isinstance(entry, dict):
            continue

        url = str(entry.get("url") or "").strip()
        if not url:
            continue

        title = _collapse(entry.get("title"))[:500] or url
        snippet = _collapse(entry.get("content") or entry.get("snippet"))[
            :SNIPPET_MAX_CHARS
        ]
        raw_content = entry.get("raw_content")
        content = (
            _collapse(raw_content)[:CONTENT_MAX_CHARS] if raw_content else None
        )

        try:
            score = float(entry.get("score") or 0.0)
        except (TypeError, ValueError):
            score = 0.0

        published = entry.get("published_date")
        results.append(
            SearchResult(
                title=title,
                url=url[:1000],
                snippet=snippet,
                score=score,
                content=content,
                published_date=str(published)[:50] if published else None,
            )
        )
    return results


class TavilyProvider(ResearchProvider):
    """The only module that talks to Tavily directly.

    Query text and result content are never logged: only status, result count
    and latency.
    """

    name = "tavily"

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = (
            api_key if api_key is not None else settings.tavily_api_key
        ).strip()
        self.base_url = (base_url or settings.tavily_base_url).rstrip("/")
        self.timeout = timeout or settings.research_timeout_seconds
        # Tests inject a mock transport; production leaves this None.
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self.api_key)

    async def search(
        self,
        query: str,
        max_results: int = 5,
        search_depth: str = "basic",
        include_content: bool = False,
    ) -> list[SearchResult]:
        if not self.is_configured():
            raise ResearchNotConfiguredError()

        payload = {
            "query": query,
            "max_results": max(1, min(int(max_results), MAX_RESULTS_LIMIT)),
            "search_depth": (
                search_depth if search_depth in SEARCH_DEPTHS else "basic"
            ),
            "include_answer": False,
            "include_raw_content": bool(include_content),
        }
        # The key travels in the header so it never appears in the body or a log.
        headers = {"Authorization": f"Bearer {self.api_key}"}

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, transport=self._transport
            ) as client:
                response = await client.post(
                    f"{self.base_url}/search", json=payload, headers=headers
                )
        except httpx.TimeoutException as exc:
            logger.warning("Tavily search timed out")
            raise ResearchFailedError(
                "The research provider timed out."
            ) from exc
        except httpx.HTTPError as exc:
            logger.warning("Tavily unreachable: %s", type(exc).__name__)
            raise ResearchFailedError(
                "The research provider is not reachable."
            ) from exc

        if response.status_code in (401, 403):
            logger.warning(
                "Tavily rejected the API key: status=%s", response.status_code
            )
            raise ResearchFailedError(
                "The research provider rejected the API key."
            )
        if response.status_code == 429:
            logger.warning("Tavily rate limited the request")
            raise ResearchFailedError("The research provider is rate limited.")
        if response.status_code >= 400:
            logger.warning("Tavily HTTP %s", response.status_code)
            raise ResearchFailedError()

        try:
            data = response.json()
        except ValueError as exc:
            logger.warning("Tavily returned unparsable JSON")
            raise ResearchFailedError(
                "The research provider returned an unreadable response."
            ) from exc

        if not isinstance(data, dict):
            logger.warning("Tavily returned an unexpected payload shape")
            raise ResearchFailedError(
                "The research provider returned an unreadable response."
            )
        if data.get("error"):
            logger.warning("Tavily reported an error")
            raise ResearchFailedError()

        results = _normalise(data.get("results"))
        logger.info("Tavily search complete: results=%s", len(results))
        return results


def get_provider() -> ResearchProvider:
    """Build the configured provider, or raise when none is set up."""
    provider = TavilyProvider()
    if not provider.is_configured():
        raise ResearchNotConfiguredError()
    return provider
