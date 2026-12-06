from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque


class RateLimiter:
    """In-memory sliding-window limiter keyed by caller identity (IP).

    State lives in this process only: it protects a single-owner local
    deployment, and it is deliberately not a distributed limiter.
    """

    def __init__(self, max_calls: int, period_seconds: int) -> None:
        self.max_calls = max_calls
        self.period_seconds = period_seconds
        self._calls: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def is_allowed(self, key: str) -> bool:
        """Record one call for ``key`` and report whether it is allowed."""
        now = time.monotonic()
        cutoff = now - self.period_seconds

        async with self._lock:
            calls = self._calls[key]
            # Drop timestamps that fell out of the window.
            while calls and calls[0] <= cutoff:
                calls.popleft()

            if len(calls) >= self.max_calls:
                return False

            calls.append(now)
            self._prune(cutoff)
            return True

    def _prune(self, cutoff: float) -> None:
        """Forget keys whose whole window has expired."""
        stale = [
            key
            for key, calls in self._calls.items()
            if not calls or calls[-1] <= cutoff
        ]
        for key in stale:
            del self._calls[key]

    def reset(self) -> None:
        """Clear all recorded calls (used by tests and after config changes)."""
        self._calls.clear()


login_limiter = RateLimiter(max_calls=10, period_seconds=60)
otp_limiter = RateLimiter(max_calls=5, period_seconds=300)
