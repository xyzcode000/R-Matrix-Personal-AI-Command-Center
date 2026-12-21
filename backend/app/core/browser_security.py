from __future__ import annotations

import hashlib
import hmac
import json
import logging
import uuid
from urllib.parse import urlsplit

from fastapi import FastAPI
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES, GZipMiddleware
from starlette.requests import cookie_parser
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.security import SESSION_COOKIE_NAME

logger = logging.getLogger("r_matrix.security")

CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# Login and verify-otp cannot send a token yet: there is no session before
# them. Their Origin is still checked, so a cross-site form post is refused.
CSRF_TOKEN_EXEMPT_PATHS = frozenset({
    "/api/v1/auth/login",
    "/api/v1/auth/verify-otp",
    # Dev-only session route (M10 Stage A): there is no session before it, so it
    # cannot send a token. Its Origin is still checked. The route exists only
    # when DEV_AUTO_SESSION is on; see app/api/v1/dev.py.
    "/api/v1/dev/session",
})
# The webhook authenticates with its own shared secret and is called by
# Telegram, which sends no Origin and no cookie.
ORIGIN_EXEMPT_PATHS = frozenset({"/api/v1/telegram/webhook"})

CORS_METHODS = ["GET", "POST", "PATCH", "DELETE", "OPTIONS"]
CORS_HEADERS = ["Content-Type", "X-CSRF-Token"]
# Smaller JSON bodies are not worth the CPU, and the default excluded types
# include text/event-stream, so a stream is never buffered by the compressor.
GZIP_MINIMUM_SIZE = 1024

STATIC_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}
HSTS_HEADER = {"Strict-Transport-Security": "max-age=31536000; includeSubDomains"}


def _normalize_origin(value: str) -> str:
    return value.strip().rstrip("/").lower()


def request_origin(headers: Headers) -> str | None:
    """The browser origin behind a request, from Origin or else Referer."""
    origin = headers.get("origin")
    if origin:
        return _normalize_origin(origin)

    referer = headers.get("referer")
    if referer:
        parts = urlsplit(referer)
        if parts.scheme and parts.netloc:
            return _normalize_origin(f"{parts.scheme}://{parts.netloc}")
    return None


def csrf_token(secret_key: str, session_token: str) -> str:
    """Per-session CSRF token: HMAC-SHA256(secret_key, session_token)."""
    return hmac.new(
        secret_key.encode("utf-8"),
        session_token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def csrf_token_is_valid(
    secret_key: str, session_token: str, provided: str | None
) -> bool:
    if not provided:
        return False
    return hmac.compare_digest(csrf_token(secret_key, session_token), provided.strip())


def ensure_explicit_origins(origins: list[str]) -> None:
    """Refuse to start with a wildcard origin.

    With ``allow_credentials=True`` a wildcard would let any site read the
    owner's data with the session cookie attached, and it would also defeat the
    CSRF Origin check.
    """
    if any(_normalize_origin(origin) == "*" for origin in origins):
        raise RuntimeError(
            "ALLOWED_ORIGINS must list explicit origins. '*' is refused because "
            "the session cookie is sent with credentials."
        )
    if not origins:
        raise RuntimeError("ALLOWED_ORIGINS must list at least one origin.")


class SecurityHeadersMiddleware:
    """Adds the fixed browser-hardening headers to every HTTP response."""

    def __init__(self, app: ASGIApp, *, hsts: bool) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        is_api = scope["path"].startswith("/api/")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in STATIC_HEADERS.items():
                    headers[name] = value
                if is_api:
                    # Keep no-transform on streams so compression proxies do not
                    # buffer SSE; no-store still applies to every API response.
                    if "no-transform" in (headers.get("cache-control") or "").lower():
                        headers["Cache-Control"] = "no-store, no-transform"
                    else:
                        headers["Cache-Control"] = "no-store"
                if self.hsts:
                    for name, value in HSTS_HEADER.items():
                        headers[name] = value
            await send(message)

        await self.app(scope, receive, send_with_headers)


class UnhandledErrorMiddleware:
    """Answers an unhandled exception with the standard 500 envelope.

    Starlette's own catch-all is the outermost layer of the whole app, outside
    every middleware added here, so a crash inside a route would answer with no
    CORS header and the browser would report "Failed to fetch" instead of the
    error. This layer sits inside CORS and inside the security headers, so a
    500 stays readable and hardened like every other response.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = False

        async def send_tracked(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, send_tracked)
        except Exception as exc:  # noqa: BLE001 - this is the last safety net
            if started:
                # Headers are already on the wire; only the outer layer can
                # report this without corrupting the response.
                raise
            correlation_id = str(uuid.uuid4())
            # Type and location only: never a message, a body or a secret.
            logger.error(
                "Unhandled %s | method=%s | path=%s | correlation_id=%s",
                exc.__class__.__name__,
                scope.get("method"),
                scope.get("path"),
                correlation_id,
                exc_info=exc,
            )
            body = json.dumps(
                {
                    "error": {
                        "code": "internal_error",
                        "message": "An unexpected error occurred.",
                        "correlation_id": correlation_id,
                    }
                }
            ).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 500,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})


class CsrfMiddleware:
    """Checks Origin, then the CSRF token, on every cookie-authenticated write."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        secret_key: str,
        allowed_origins: list[str],
    ) -> None:
        self.app = app
        self.secret_key = secret_key
        self.allowed_origins = {
            _normalize_origin(origin) for origin in allowed_origins
        }

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope["method"].upper()
        path = (scope["path"].rstrip("/") or "/")

        if method in SAFE_METHODS or path in ORIGIN_EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        origin = request_origin(headers)
        if origin is None or origin not in self.allowed_origins:
            await self._reject(
                scope, send, "Request origin is not allowed.", origin
            )
            return

        if path in CSRF_TOKEN_EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return

        # A request with no session cookie is not authenticated, so the auth
        # layer answers it with 401. There is no session to protect.
        session_token = cookie_parser(headers.get("cookie", "")).get(
            SESSION_COOKIE_NAME
        )
        if not session_token:
            await self.app(scope, receive, send)
            return

        if not csrf_token_is_valid(
            self.secret_key, session_token, headers.get(CSRF_HEADER)
        ):
            await self._reject(
                scope, send, "CSRF token is missing or invalid.", origin
            )
            return

        await self.app(scope, receive, send)

    async def _reject(
        self,
        scope: Scope,
        send: Send,
        message: str,
        origin: str | None,
    ) -> None:
        correlation_id = str(uuid.uuid4())
        # Origin is safe to log (it is not a secret); the token and the cookie
        # are never logged.
        logger.warning(
            "CSRF check failed: %s | method=%s | path=%s | origin=%s | correlation_id=%s",
            message,
            scope["method"],
            scope["path"],
            origin or "absent",
            correlation_id,
        )
        body = json.dumps(
            {
                "error": {
                    "code": "csrf_failed",
                    "message": message,
                    "correlation_id": correlation_id,
                }
            }
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def add_browser_security(app: FastAPI, settings) -> None:
    """Install CORS, GZip, CSRF and security-header middleware.

    Called on the app before it starts, so a wildcard origin refuses startup
    instead of silently running in an unsafe mode.

    Starlette wraps the app in the reverse order the middleware was added, so
    the middleware added *last* is the outermost layer. CORS is added last on
    purpose: a browser must be able to read every response for an allowed
    origin, including one the CSRF check, the security headers or an error
    handler produced. A refused CSRF request used to be unreadable in the
    browser because CORS was inside the CSRF layer and never saw its response.

    Order, outermost first: CORS, GZip, security headers, the 500 guard, CSRF,
    routes. GZip sits inside CORS (a preflight needs no compression) and outside
    the handlers, so a JSON error is compressed like any other response. A
    stream is excluded by content type, so GZip never buffers text/event-stream.
    """
    origins = list(settings.allowed_origins)
    ensure_explicit_origins(origins)

    app.add_middleware(
        CsrfMiddleware,
        secret_key=settings.secret_key,
        allowed_origins=origins,
    )
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(
        SecurityHeadersMiddleware,
        hsts=settings.app_env == "production",
    )
    app.add_middleware(
        GZipMiddleware,
        minimum_size=GZIP_MINIMUM_SIZE,
        # Explicit, so nobody has to guess whether a stream is compressed.
        exclude_content_types=DEFAULT_EXCLUDED_CONTENT_TYPES,
    )
    # Added last, so it is the outermost layer and every response leaves with
    # the CORS headers an allowed origin needs to read it.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=CORS_METHODS,
        allow_headers=CORS_HEADERS,
    )

    # The test client reads these to build requests a browser would send.
    app.state.csrf_secret = settings.secret_key
    app.state.allowed_origins = origins
