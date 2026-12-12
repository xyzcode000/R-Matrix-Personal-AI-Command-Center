from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncGenerator

import httpx

from app.core.config import get_settings
from app.core.errors import ServiceUnavailableError

logger = logging.getLogger("r_matrix.ai.ollama")

settings = get_settings()

# Ollama accepts a list of inputs per call; small batches keep one bad text
# from costing a whole document.
EMBED_BATCH_SIZE = 16

# A model listing that times out means Ollama is busy or still starting, not
# that the model is absent. The two cases get different messages.
BUSY_MESSAGE = "The local model is busy or starting. Try again in a moment."
UNREACHABLE_MESSAGE = "Ollama is not reachable."

# A warm-up only loads the model into memory; one token is enough.
WARM_UP_PROMPT_TOKENS = 1
WARM_UP_MARGIN_SECONDS = 6.0


class OllamaProvider:
    """The only module that talks to Ollama directly.

    Message content is never logged: only model, latency and finish reason.
    """

    def __init__(self) -> None:
        self.base_url = settings.ollama_base_url.rstrip("/")
        self.default_model = settings.ollama_model

    async def _fetch_models(self) -> list[str]:
        """Model names, raising on a timeout or a connection error.

        The timeout is deliberately generous: a busy Ollama answers /api/tags
        slowly, and calling that "model not installed" is the bug this fixes.
        """
        timeout = float(settings.ollama_check_timeout_seconds)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(f"{self.base_url}/api/tags")
            response.raise_for_status()
            payload = response.json()
        return [
            entry["name"]
            for entry in payload.get("models", [])
            if isinstance(entry, dict) and entry.get("name")
        ]

    async def check_availability(self) -> dict:
        """Report whether Ollama is reachable and which models it has."""
        try:
            models = await self._fetch_models()
        except Exception as exc:  # noqa: BLE001 - health checks never raise
            logger.warning("Ollama availability check failed: %s", type(exc).__name__)
            return {"available": False, "error": type(exc).__name__}
        return {"available": True, "models": models}

    async def model_state(self, model_name: str) -> str:
        """"ready" when the model is pulled, "missing" when it is not.

        A slow or unreachable Ollama raises ServiceUnavailableError instead of
        returning "missing", so a busy server is never reported as a model that
        is not installed.
        """
        if not model_name:
            return "missing"
        try:
            models = await self._fetch_models()
        except httpx.TimeoutException as exc:
            logger.warning(
                "Ollama model check timed out: model=%s timeout_s=%s",
                model_name,
                settings.ollama_check_timeout_seconds,
            )
            raise ServiceUnavailableError(BUSY_MESSAGE) from exc
        except httpx.HTTPError as exc:
            logger.warning(
                "Ollama unreachable during model check: %s", type(exc).__name__
            )
            raise ServiceUnavailableError(UNREACHABLE_MESSAGE) from exc

        # Ollama reports "llama3:latest" for a request for "llama3".
        wanted = model_name if ":" in model_name else f"{model_name}:latest"
        if any(entry == model_name or entry == wanted for entry in models):
            return "ready"
        return "missing"

    async def check_model_available(self, model_name: str) -> bool:
        """True only when the model is installed.

        Busy, starting and unreachable Ollama raise ServiceUnavailableError
        with their own message; they are not the same as a missing model.
        """
        return await self.model_state(model_name) == "ready"

    async def ensure_model_ready(self, model_name: str) -> None:
        """Raise the right 503 for a missing model or a busy Ollama."""
        if not await self.check_model_available(model_name):
            raise ServiceUnavailableError(
                f"Model '{model_name}' is not available in Ollama."
            )

    async def warm_up(self) -> dict:
        """Load the chat model and the embedding model into memory.

        Best effort: a failure is logged and nothing is raised, so startup is
        never delayed or blocked by Ollama. Only the model name and the latency
        are logged, never a prompt or a completion.
        """
        results: dict[str, dict] = {}
        timeout = float(settings.ollama_check_timeout_seconds) + WARM_UP_MARGIN_SECONDS

        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(
                    f"{self.base_url}/api/chat",
                    json={
                        "model": self.default_model,
                        "messages": [{"role": "user", "content": "hi"}],
                        "stream": False,
                        "options": {"num_predict": WARM_UP_PROMPT_TOKENS},
                    },
                )
                response.raise_for_status()
            results["chat"] = {
                "model": self.default_model,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "loaded": True,
            }
        except Exception as exc:  # noqa: BLE001 - warm-up must never fail startup
            results["chat"] = {
                "model": self.default_model,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "loaded": False,
                "reason": type(exc).__name__,
            }

        started = time.perf_counter()
        try:
            await self.embed(["warm up"], timeout=timeout)
            results["embedding"] = {
                "model": settings.embedding_model,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "loaded": True,
            }
        except Exception as exc:  # noqa: BLE001
            results["embedding"] = {
                "model": settings.embedding_model,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "loaded": False,
                "reason": type(exc).__name__,
            }

        logger.info(
            "Ollama warm-up: chat_model=%s chat_latency_ms=%s chat_loaded=%s "
            "embedding_model=%s embedding_latency_ms=%s embedding_loaded=%s",
            results["chat"]["model"],
            results["chat"]["latency_ms"],
            results["chat"]["loaded"],
            results["embedding"]["model"],
            results["embedding"]["latency_ms"],
            results["embedding"]["loaded"],
        )
        return results

    async def generate(
        self,
        messages: list[dict],
        model: str | None = None,
        tools: list[dict] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        timeout: float = 120.0,
    ) -> dict:
        """Non-streaming chat completion."""
        model_name = model or self.default_model
        payload: dict = {
            "model": model_name,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        if tools:
            payload["tools"] = tools

        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(f"{self.base_url}/api/chat", json=payload)
        except httpx.TimeoutException as exc:
            logger.warning("Ollama generate timed out: model=%s", model_name)
            raise ServiceUnavailableError("Ollama request timed out.") from exc
        except httpx.HTTPError as exc:
            logger.warning("Ollama unreachable: %s", type(exc).__name__)
            raise ServiceUnavailableError("Ollama is not reachable.") from exc

        latency_ms = int((time.perf_counter() - started) * 1000)

        if response.status_code == 404:
            raise ServiceUnavailableError(
                f"Model '{model_name}' not available in Ollama."
            )
        if response.status_code >= 400:
            logger.warning(
                "Ollama HTTP %s: model=%s", response.status_code, model_name
            )
            raise ServiceUnavailableError("Ollama returned an error.")

        try:
            data = response.json()
        except ValueError as exc:
            logger.warning("Ollama returned unparsable JSON: model=%s", model_name)
            raise ServiceUnavailableError("Ollama returned an unreadable response.") from exc

        if data.get("error"):
            raise ServiceUnavailableError(
                f"Model '{model_name}' not available in Ollama."
            )

        message = data.get("message") or {}
        tool_calls = message.get("tool_calls") or data.get("tool_calls")
        content = message.get("content") or ""
        finish_reason = data.get("done_reason") or (
            "tool_calls" if tool_calls else "stop"
        )

        logger.info(
            "Ollama generate: model=%s latency_ms=%s finish_reason=%s",
            model_name,
            latency_ms,
            finish_reason,
        )

        return {
            "content": content,
            "model": data.get("model") or model_name,
            "finish_reason": finish_reason,
            "tool_calls": tool_calls,
            "prompt_tokens": int(data.get("prompt_eval_count") or 0),
            "completion_tokens": int(data.get("eval_count") or 0),
            "latency_ms": latency_ms,
        }

    async def embed(
        self,
        texts: list[str],
        model: str | None = None,
        timeout: float = 120.0,
    ) -> list[list[float]]:
        """Vectors for a batch of texts, in the same order.

        Ollama's /api/embed accepts a list, so texts are sent in batches of
        EMBED_BATCH_SIZE. Text is never logged: only the model, count and
        latency. Failures raise ServiceUnavailableError, like generate().
        """
        if not texts:
            return []

        model_name = model or settings.embedding_model
        vectors: list[list[float]] = []

        for start in range(0, len(texts), EMBED_BATCH_SIZE):
            batch = texts[start : start + EMBED_BATCH_SIZE]
            payload = {"model": model_name, "input": batch}

            started = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    response = await client.post(
                        f"{self.base_url}/api/embed", json=payload
                    )
            except httpx.TimeoutException as exc:
                logger.warning("Ollama embed timed out: model=%s", model_name)
                raise ServiceUnavailableError("Ollama embedding request timed out.") from exc
            except httpx.HTTPError as exc:
                logger.warning("Ollama embed unreachable: %s", type(exc).__name__)
                raise ServiceUnavailableError("Ollama is not reachable.") from exc

            latency_ms = int((time.perf_counter() - started) * 1000)

            if response.status_code == 404:
                raise ServiceUnavailableError(
                    f"Embedding model '{model_name}' not available in Ollama."
                )
            if response.status_code >= 400:
                logger.warning(
                    "Ollama embed HTTP %s: model=%s",
                    response.status_code,
                    model_name,
                )
                raise ServiceUnavailableError("Ollama returned an error.")

            try:
                data = response.json()
            except ValueError as exc:
                logger.warning(
                    "Ollama embed returned unparsable JSON: model=%s", model_name
                )
                raise ServiceUnavailableError(
                    "Ollama returned an unreadable response."
                ) from exc

            if data.get("error"):
                raise ServiceUnavailableError(
                    f"Embedding model '{model_name}' not available in Ollama."
                )

            batch_vectors = data.get("embeddings") or []
            if len(batch_vectors) != len(batch):
                logger.warning(
                    "Ollama embed count mismatch: model=%s expected=%s got=%s",
                    model_name,
                    len(batch),
                    len(batch_vectors),
                )
                raise ServiceUnavailableError(
                    "Ollama returned the wrong number of embeddings."
                )

            vectors.extend([list(vector) for vector in batch_vectors])
            logger.info(
                "Ollama embed: model=%s count=%s dim=%s latency_ms=%s",
                model_name,
                len(batch),
                len(batch_vectors[0]) if batch_vectors else 0,
                latency_ms,
            )

        return vectors

    async def check_embedding_available(self) -> bool:
        """True when the configured embedding model is pulled and usable."""
        try:
            vectors = await self.embed(["ping"], timeout=15.0)
        except Exception:  # noqa: BLE001 - a health check never raises
            return False
        return bool(vectors and vectors[0])

    async def stream(
        self,
        messages: list[dict],
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        timeout: float = 120.0,
    ) -> AsyncGenerator[str, None]:
        """Stream assistant text chunks, ending with the "[DONE]" sentinel.

        Ollama's /api/chat returns newline-delimited JSON, not SSE, so this
        reads lines directly instead of using an SSE decoder.
        """
        model_name = model or self.default_model
        payload = {
            "model": model_name,
            "messages": messages,
            "stream": True,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }

        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream(
                    "POST",
                    f"{self.base_url}/api/chat",
                    json=payload,
                ) as response:
                    if response.status_code == 404:
                        yield f"[ERROR: Model '{model_name}' not available in Ollama.]"
                        return
                    if response.status_code >= 400:
                        logger.warning(
                            "Ollama stream HTTP %s: model=%s",
                            response.status_code,
                            model_name,
                        )
                        yield "[ERROR: Ollama returned an error.]"
                        return

                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            chunk = json.loads(line)
                        except ValueError:
                            continue

                        if chunk.get("error"):
                            logger.warning(
                                "Ollama stream error: model=%s", model_name
                            )
                            yield "[ERROR: Ollama reported an error.]"
                            return

                        content = (chunk.get("message") or {}).get("content") or ""
                        if content:
                            yield content

                        if chunk.get("done"):
                            break
        except httpx.TimeoutException:
            logger.warning("Ollama stream timed out: model=%s", model_name)
            yield "[ERROR: Ollama request timed out.]"
            return
        except httpx.HTTPError as exc:
            logger.warning("Ollama stream unreachable: %s", type(exc).__name__)
            yield "[ERROR: Ollama is not reachable.]"
            return

        logger.info(
            "Ollama stream complete: model=%s latency_ms=%s",
            model_name,
            int((time.perf_counter() - started) * 1000),
        )
        yield "[DONE]"
