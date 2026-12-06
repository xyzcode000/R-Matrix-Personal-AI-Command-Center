from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.errors import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    InternalError,
    NotFoundError,
    RMatrixError,
    ServiceUnavailableError,
    ValidationError,
    register_error_handlers,
)

ERROR_CASES = [
    (NotFoundError, "not_found", 404),
    (ValidationError, "validation_error", 422),
    (AuthenticationError, "authentication_error", 401),
    (AuthorizationError, "authorization_error", 403),
    (ConflictError, "conflict", 409),
    (ServiceUnavailableError, "service_unavailable", 503),
    (InternalError, "internal_error", 500),
]


def test_rmatrix_error_raises_and_is_caught() -> None:
    with pytest.raises(RMatrixError) as excinfo:
        raise RMatrixError("something went wrong", detail="safe detail")

    error = excinfo.value
    assert error.message == "something went wrong"
    assert error.detail == "safe detail"
    assert error.code == "internal_error"


@pytest.mark.parametrize(("error_class", "expected_code", "expected_status"), ERROR_CASES)
def test_subclass_default_codes(error_class, expected_code, expected_status) -> None:
    assert error_class.code == expected_code

    instance = error_class()
    assert instance.code == expected_code
    assert instance.status_code == expected_status
    assert instance.message


@pytest.mark.parametrize(("error_class", "expected_code", "expected_status"), ERROR_CASES)
def test_subclasses_are_rmatrix_errors(error_class, expected_code, expected_status) -> None:
    assert issubclass(error_class, RMatrixError)
    assert isinstance(error_class(), RMatrixError)
    assert isinstance(error_class(), Exception)


def _client_with_handlers() -> TestClient:
    test_app = FastAPI()
    register_error_handlers(test_app)

    @test_app.get("/known")
    async def known() -> None:
        raise NotFoundError("No such item.", detail="item_id=42")

    @test_app.get("/unexpected")
    async def unexpected() -> None:
        raise RuntimeError("secret internals that must not leak")

    return TestClient(test_app, raise_server_exceptions=False)


def test_rmatrix_error_handler_shape() -> None:
    response = _client_with_handlers().get("/known")

    assert response.status_code == 404
    body = response.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == "not_found"
    assert body["error"]["message"] == "No such item."
    assert len(body["error"]["correlation_id"]) == 36
    assert "item_id=42" not in response.text


def test_unhandled_error_is_generic_500() -> None:
    response = _client_with_handlers().get("/unexpected")

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "internal_error"
    assert body["error"]["message"] == "An unexpected error occurred."
    assert "secret internals" not in response.text
    assert "RuntimeError" not in response.text
    assert len(body["error"]["correlation_id"]) == 36
