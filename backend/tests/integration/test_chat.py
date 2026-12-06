from __future__ import annotations

import asyncio

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import ServiceUnavailableError
from app.core.security import hash_otp
from app.models import Conversation, OTPChallenge
from app.services.ai import tools
from app.services.ai.ollama_provider import OllamaProvider

settings = get_settings()

TEST_USERNAME = "owner"
TEST_PASSWORD = "test-owner-password-2026"
OTP_CODE = "135790"

CONVERSATIONS_URL = "/api/v1/conversations"


def _ollama_models() -> list[str] | None:
    try:
        response = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=3.0)
    except Exception:  # noqa: BLE001
        return None
    if response.status_code != 200:
        return None
    return [entry["name"] for entry in response.json().get("models", [])]


OLLAMA_MODELS = _ollama_models()

requires_ollama = pytest.mark.skipif(
    OLLAMA_MODELS is None,
    reason="Ollama is not reachable on 127.0.0.1:11434",
)


@pytest.fixture
def auth_client(client, owner, session_factory):
    """A TestClient holding a live session cookie for the bootstrapped owner."""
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


def _create_conversation(auth_client, title: str = "Test conversation", model=None) -> dict:
    response = auth_client.post(
        CONVERSATIONS_URL,
        json={"title": title, "model": model},
    )
    assert response.status_code == 200
    return response.json()


# ------------------------------------------------------- CONVERSATION CRUD


def test_create_conversation(auth_client) -> None:
    body = _create_conversation(auth_client, title="Test M3")

    assert isinstance(body["id"], int)
    assert body["title"] == "Test M3"
    assert body["created_at"].endswith("Z")


def test_list_conversations_includes_new(auth_client) -> None:
    created = _create_conversation(auth_client, title="Listed")

    listed = auth_client.get(CONVERSATIONS_URL)

    assert listed.status_code == 200
    assert created["id"] in [row["id"] for row in listed.json()]


def test_get_conversation_by_id(auth_client) -> None:
    created = _create_conversation(auth_client, title="Fetch me")

    response = auth_client.get(f"{CONVERSATIONS_URL}/{created['id']}")

    assert response.status_code == 200
    assert response.json()["id"] == created["id"]
    assert response.json()["title"] == "Fetch me"


def test_get_conversation_of_another_owner_returns_404(auth_client, session_factory) -> None:
    async def _insert() -> int:
        async with session_factory() as session:
            conversation = Conversation(owner_id=999_999, title="Not mine")
            session.add(conversation)
            await session.commit()
            return conversation.id

    other_id = asyncio.run(_insert())

    assert auth_client.get(f"{CONVERSATIONS_URL}/{other_id}").status_code == 404


def test_delete_conversation_archives_it(auth_client) -> None:
    created = _create_conversation(auth_client, title="Archive me")

    response = auth_client.delete(f"{CONVERSATIONS_URL}/{created['id']}")

    assert response.status_code == 200
    assert response.json() == {"archived": True}
    assert auth_client.get(f"{CONVERSATIONS_URL}/{created['id']}").json()["archived_at"] is not None


def test_archived_conversation_excluded_from_default_list(auth_client) -> None:
    created = _create_conversation(auth_client, title="Hidden after archive")
    auth_client.delete(f"{CONVERSATIONS_URL}/{created['id']}")

    default_ids = [row["id"] for row in auth_client.get(CONVERSATIONS_URL).json()]
    all_ids = [
        row["id"]
        for row in auth_client.get(
            CONVERSATIONS_URL, params={"include_archived": True}
        ).json()
    ]

    assert created["id"] not in default_ids
    assert created["id"] in all_ids


def test_messages_empty_for_new_conversation(auth_client) -> None:
    created = _create_conversation(auth_client, title="Empty thread")

    response = auth_client.get(f"{CONVERSATIONS_URL}/{created['id']}/messages")

    assert response.status_code == 200
    assert response.json() == []


def test_unauthenticated_conversation_routes_return_401(client, owner) -> None:
    responses = [
        client.get(CONVERSATIONS_URL),
        client.post(CONVERSATIONS_URL, json={"title": "x"}),
        client.get(f"{CONVERSATIONS_URL}/1"),
        client.delete(f"{CONVERSATIONS_URL}/1"),
        client.get(f"{CONVERSATIONS_URL}/1/messages"),
        client.post(f"{CONVERSATIONS_URL}/1/chat", json={"message": "hi"}),
        client.post("/api/v1/chat/quick", json={"message": "hi"}),
    ]

    assert [response.status_code for response in responses] == [401] * len(responses)


# --------------------------------------------------------- OLLAMA ADAPTER


@requires_ollama
async def test_check_availability_reports_models() -> None:
    result = await OllamaProvider().check_availability()

    assert result["available"] is True
    assert isinstance(result["models"], list)
    assert result["models"]


@requires_ollama
async def test_check_model_available_for_default_model() -> None:
    provider = OllamaProvider()

    assert await provider.check_model_available(provider.default_model) is True
    assert await provider.check_model_available("definitely-not-installed") is False


@requires_ollama
async def test_generate_returns_expected_fields() -> None:
    result = await OllamaProvider().generate(
        [{"role": "user", "content": "Reply with the single word: pong"}],
        max_tokens=24,
    )

    assert isinstance(result["content"], str)
    assert result["model"]
    assert result["finish_reason"]
    assert isinstance(result["latency_ms"], int)
    assert isinstance(result["prompt_tokens"], int)


@requires_ollama
async def test_generate_with_unknown_model_raises() -> None:
    with pytest.raises(ServiceUnavailableError):
        await OllamaProvider().generate(
            [{"role": "user", "content": "hi"}],
            model="no-such-model:0b",
        )


@requires_ollama
def test_health_reports_ollama_available(auth_client) -> None:
    body = auth_client.get("/api/v1/health").json()

    assert body["ollama"]["available"] is True
    assert body["ollama"]["models"]
    assert body["ollama"]["default_model_ready"] is True


# --------------------------------------------------------------- CHATTING


@requires_ollama
def test_chat_non_streaming_returns_and_persists(auth_client) -> None:
    created = _create_conversation(auth_client, title="Chat test")

    response = auth_client.post(
        f"{CONVERSATIONS_URL}/{created['id']}/chat",
        json={"message": "Say the single word: hello"},
    )

    assert response.status_code == 200
    body = response.json()
    for key in (
        "conversation_id",
        "message_id",
        "content",
        "model",
        "finish_reason",
        "latency_ms",
    ):
        assert key in body
    assert body["conversation_id"] == created["id"]
    assert body["content"].strip()

    messages = auth_client.get(
        f"{CONVERSATIONS_URL}/{created['id']}/messages"
    ).json()
    assert [row["role"] for row in messages] == ["user", "assistant"]
    assert messages[0]["content"] == "Say the single word: hello"
    assert messages[1]["model_name"] == body["model"]


@requires_ollama
def test_conversation_message_count_increments(auth_client) -> None:
    created = _create_conversation(auth_client, title="Count test")
    auth_client.post(
        f"{CONVERSATIONS_URL}/{created['id']}/chat",
        json={"message": "hello"},
    )

    detail = auth_client.get(f"{CONVERSATIONS_URL}/{created['id']}").json()

    assert detail["message_count"] == 2
    assert detail["last_message_at"] is not None


@requires_ollama
def test_quick_chat_creates_conversation(auth_client) -> None:
    response = auth_client.post(
        "/api/v1/chat/quick",
        json={"message": "Reply with the single word: ok"},
    )

    assert response.status_code == 200
    body = response.json()
    assert isinstance(body["conversation_id"], int)
    assert auth_client.get(f"{CONVERSATIONS_URL}/{body['conversation_id']}").status_code == 200


@requires_ollama
def test_streaming_chat_emits_sse_chunks(auth_client) -> None:
    created = _create_conversation(auth_client, title="Stream test")

    with auth_client.stream(
        "POST",
        f"{CONVERSATIONS_URL}/{created['id']}/chat",
        json={"message": "Count from 1 to 5.", "stream": True},
    ) as response:
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]
        body = "".join(response.iter_text())

    assert body.startswith("data: ")
    assert "data: [DONE]" in body

    messages = auth_client.get(
        f"{CONVERSATIONS_URL}/{created['id']}/messages"
    ).json()
    assert [row["role"] for row in messages] == ["user", "assistant"]
    assert messages[1]["finish_reason"] == "stop"


# ----------------------------------------------------------- TOOL FRAMEWORK


def test_register_tool_adds_to_registry() -> None:
    tools.register_tool(
        name="test_echo_tool",
        description="Echoes ok.",
        parameters={"type": "object", "properties": {}, "required": []},
        handler=lambda **_: "ok",
    )

    assert "test_echo_tool" in tools.TOOL_REGISTRY


def test_get_tool_schemas_uses_ollama_format() -> None:
    schemas = tools.get_tool_schemas()

    entry = next(
        schema
        for schema in schemas
        if schema["function"]["name"] == "get_current_time"
    )
    assert entry["type"] == "function"
    assert set(entry["function"]) == {"name", "description", "parameters"}


def test_execute_registered_tool_returns_result() -> None:
    result = asyncio.run(tools.execute_tool("get_current_time", {}))

    assert result["error"] is None
    assert "UTC" in result["result"]["datetime"]


def test_execute_unknown_tool_returns_error() -> None:
    assert asyncio.run(tools.execute_tool("nope_tool", {})) == {
        "result": None,
        "error": "Unknown tool.",
    }


def test_duplicate_tool_registration_raises() -> None:
    tools.register_tool(
        name="dup_tool_check",
        description="First registration.",
        parameters={},
        handler=lambda **_: None,
    )

    with pytest.raises(ValueError):
        tools.register_tool(
            name="dup_tool_check",
            description="Second registration.",
            parameters={},
            handler=lambda **_: None,
        )


# --------------------------------------------------------- PROVIDER OFFLINE


def test_chat_returns_503_when_provider_offline(auth_client, monkeypatch) -> None:
    async def _ready(self, model_name: str) -> bool:
        return True

    async def _unreachable(self, *args, **kwargs):
        raise ServiceUnavailableError("Ollama is not reachable.")

    monkeypatch.setattr(OllamaProvider, "check_model_available", _ready)
    monkeypatch.setattr(OllamaProvider, "generate", _unreachable)

    created = _create_conversation(auth_client, title="Offline test")
    response = auth_client.post(
        f"{CONVERSATIONS_URL}/{created['id']}/chat",
        json={"message": "hello"},
    )

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "service_unavailable"
    assert set(body["error"]) == {"code", "message", "correlation_id"}
