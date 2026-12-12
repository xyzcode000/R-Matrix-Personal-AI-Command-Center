"""A busy Ollama is not a missing model, and the warm-up never blocks startup."""

from __future__ import annotations

import logging

import httpx
import pytest

from app.core.config import get_settings
from app.core.errors import ServiceUnavailableError
from app.services.ai import ollama_provider as provider_module
from app.services.ai.ollama_provider import (
    BUSY_MESSAGE,
    UNREACHABLE_MESSAGE,
    OllamaProvider,
)

# Captured before the autouse conftest fixture stubs embed() for the whole run.
REAL_EMBED = OllamaProvider.embed


def test_check_timeout_defaults_to_twenty_seconds() -> None:
    assert get_settings().ollama_check_timeout_seconds == 20


async def test_busy_ollama_is_reported_as_busy(monkeypatch) -> None:
    async def _timeout(self):  # noqa: ANN001
        raise httpx.ReadTimeout("busy")

    monkeypatch.setattr(OllamaProvider, "_fetch_models", _timeout)

    with pytest.raises(ServiceUnavailableError) as error:
        await OllamaProvider().model_state("llama3")

    assert error.value.message == BUSY_MESSAGE
    assert error.value.status_code == 503


async def test_busy_ollama_stops_a_chat_turn_with_the_busy_message(
    monkeypatch,
) -> None:
    async def _timeout(self):  # noqa: ANN001
        raise httpx.ReadTimeout("busy")

    monkeypatch.setattr(OllamaProvider, "_fetch_models", _timeout)

    with pytest.raises(ServiceUnavailableError) as error:
        await OllamaProvider().ensure_model_ready("llama3")

    assert error.value.message == BUSY_MESSAGE


async def test_missing_model_is_not_reported_as_busy(monkeypatch) -> None:
    async def _models(self):  # noqa: ANN001
        return ["llama3:latest", "nomic-embed-text:latest"]

    monkeypatch.setattr(OllamaProvider, "_fetch_models", _models)
    provider = OllamaProvider()

    assert await provider.model_state("llama3") == "ready"
    assert await provider.model_state("nomic-embed-text") == "ready"
    assert await provider.model_state("mistral") == "missing"
    assert await provider.check_model_available("llama3") is True
    assert await provider.check_model_available("mistral") is False

    with pytest.raises(ServiceUnavailableError) as error:
        await provider.ensure_model_ready("mistral")

    assert error.value.message == "Model 'mistral' is not available in Ollama."
    assert error.value.message != BUSY_MESSAGE


async def test_unreachable_ollama_has_its_own_message(monkeypatch) -> None:
    async def _down(self):  # noqa: ANN001
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(OllamaProvider, "_fetch_models", _down)

    with pytest.raises(ServiceUnavailableError) as error:
        await OllamaProvider().model_state("llama3")

    assert error.value.message == UNREACHABLE_MESSAGE


class _FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "error",
                request=httpx.Request("POST", "http://127.0.0.1:11434"),
                response=None,  # type: ignore[arg-type]
            )

    def json(self) -> dict:
        return self._payload


class _FakeClient:
    """Stands in for httpx.AsyncClient: no network, no model loaded."""

    def __init__(self, *args, **kwargs) -> None:  # noqa: ANN002, ANN003
        pass

    async def __aenter__(self):  # noqa: ANN201
        return self

    async def __aexit__(self, *exc):  # noqa: ANN002, ANN201
        return False

    async def post(self, url: str, **kwargs):  # noqa: ANN003, ANN201
        if url.endswith("/api/embed"):
            return _FakeResponse({"embeddings": [[0.1, 0.2]]})
        return _FakeResponse({"message": {"content": ""}})

    async def get(self, url: str, **kwargs):  # noqa: ANN003, ANN201
        return _FakeResponse({"models": []})


async def test_warm_up_loads_both_models_and_logs_no_text(
    monkeypatch, caplog
) -> None:
    monkeypatch.setattr(provider_module.httpx, "AsyncClient", _FakeClient)
    monkeypatch.setattr(OllamaProvider, "embed", REAL_EMBED)
    caplog.set_level(logging.INFO, logger="r_matrix.ai.ollama")

    results = await OllamaProvider().warm_up()

    assert results["chat"]["loaded"] is True
    assert results["embedding"]["loaded"] is True
    assert isinstance(results["chat"]["latency_ms"], int)

    logged = caplog.text
    assert "Ollama warm-up" in logged
    assert "llama3" in logged
    # Only names and latencies: the prompts never reach the log.
    assert "warm up" not in logged
    assert '"role"' not in logged


async def test_warm_up_never_raises_when_ollama_is_down(monkeypatch) -> None:
    class _Down(_FakeClient):
        async def post(self, url, **kwargs):  # noqa: ANN001, ANN003, ANN201
            raise httpx.ConnectError("refused")

    monkeypatch.setattr(provider_module.httpx, "AsyncClient", _Down)
    monkeypatch.setattr(OllamaProvider, "embed", REAL_EMBED)

    results = await OllamaProvider().warm_up()

    assert results["chat"]["loaded"] is False
    assert results["chat"]["reason"] == "ConnectError"
    assert results["embedding"]["loaded"] is False


async def test_startup_warm_up_is_off_during_tests() -> None:
    from app.main import _warm_up_models

    # tests/conftest.py sets OLLAMA_WARM_UP_ON_STARTUP=0 before importing app.
    assert get_settings().ollama_warm_up_on_startup is False

    # Returns at once and calls nothing.
    await _warm_up_models()
