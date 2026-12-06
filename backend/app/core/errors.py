from __future__ import annotations

import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger("r_matrix.errors")


class RMatrixError(Exception):
    """Base class for every expected, structured application error."""

    code: str = "internal_error"
    status_code: int = 500
    default_message: str = "An error occurred."

    def __init__(
        self,
        message: str | None = None,
        *,
        detail: str | None = None,
        code: str | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.code = code or type(self).code
        self.detail = detail
        super().__init__(self.message)


class NotFoundError(RMatrixError):
    code = "not_found"
    status_code = 404
    default_message = "The requested resource was not found."


class ValidationError(RMatrixError):
    code = "validation_error"
    status_code = 422
    default_message = "The request could not be validated."


class AuthenticationError(RMatrixError):
    code = "authentication_error"
    status_code = 401
    default_message = "Authentication is required."


class AuthorizationError(RMatrixError):
    code = "authorization_error"
    status_code = 403
    default_message = "You are not allowed to perform this action."


class ConflictError(RMatrixError):
    code = "conflict"
    status_code = 409
    default_message = "The request conflicts with the current state."


class RateLimitError(RMatrixError):
    code = "rate_limited"
    status_code = 429
    default_message = "Too many requests. Try again later."


class ServiceUnavailableError(RMatrixError):
    code = "service_unavailable"
    status_code = 503
    default_message = "A required service is unavailable."


class InternalError(RMatrixError):
    code = "internal_error"
    status_code = 500
    default_message = "An unexpected error occurred."


def _error_payload(code: str, message: str, correlation_id: str) -> dict[str, dict[str, str]]:
    return {
        "error": {
            "code": code,
            "message": message,
            "correlation_id": correlation_id,
        }
    }


def register_error_handlers(app: FastAPI) -> None:
    """Install JSON error responses for known and unexpected failures."""

    @app.exception_handler(RMatrixError)
    async def _rmatrix_error_handler(request: Request, exc: RMatrixError) -> JSONResponse:
        correlation_id = str(uuid.uuid4())
        log = logger.error if exc.status_code >= 500 else logger.warning
        log(
            "%s %s -> %s | code=%s | message=%s | detail=%s | correlation_id=%s",
            request.method,
            request.url.path,
            exc.status_code,
            exc.code,
            exc.message,
            exc.detail,
            correlation_id,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(exc.code, exc.message, correlation_id),
        )

    @app.exception_handler(RequestValidationError)
    async def _request_validation_error_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        # Keep every 4xx in the same envelope instead of FastAPI's {"detail": ...}.
        correlation_id = str(uuid.uuid4())
        logger.warning(
            "%s %s -> 422 | request validation failed | correlation_id=%s",
            request.method,
            request.url.path,
            correlation_id,
        )
        return JSONResponse(
            status_code=422,
            content=_error_payload(
                "validation_error",
                "The request could not be validated.",
                correlation_id,
            ),
        )

    @app.exception_handler(Exception)
    async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        correlation_id = str(uuid.uuid4())
        # Full traceback goes to the log only, never to the client.
        logger.error(
            "%s %s -> 500 | unhandled %s | correlation_id=%s",
            request.method,
            request.url.path,
            exc.__class__.__name__,
            correlation_id,
            exc_info=exc,
        )
        return JSONResponse(
            status_code=500,
            content=_error_payload(
                "internal_error",
                "An unexpected error occurred.",
                correlation_id,
            ),
        )
