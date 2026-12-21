from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import RateLimitError, ServiceUnavailableError
from app.core.security import hash_otp, utcnow_naive
from app.models import MemoryItem, OTPChallenge
from app.repositories.memory import MemoryRepository
from app.services.ai import orchestrator as orchestrator_module
from app.services.ai.ollama_provider import OllamaProvider
from app.services.ai.orchestrator import ChatOrchestrator
from app.services.memory.extractor import extract_memory_candidates
from app.services.memory.retrieval import build_memory_context, get_relevant_memory

settings = get_settings()

TEST_USERNAME = "owner"
TEST_PASSWORD = "test-owner-password-2026"
OTP_CODE = "135790"

MEMORY_URL = "/api/v1/memory"

VALID_CATEGORIES = ("profile", "project", "preference", "fact", "temporary")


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


def _make_item(owner_id: int, content: str, **overrides) -> MemoryItem:
    values = {
        "owner_id": owner_id,
        "content": content,
        "category": "fact",
        "source_type": "conversation",
        "source_id": 1,
        "source_detail": "messages 2",
        "confidence": 0.9,
        "approval_state": "pending",
    }
    values.update(overrides)
    return MemoryItem(**values)


@asynccontextmanager
async def _seeded(session_factory, items: list[MemoryItem]):
    """Persist items in their own session, then yield a session for assertions."""
    async with session_factory() as session:
        repository = MemoryRepository()
        for item in items:
            await repository.create(session, item)
        await session.commit()
        yield session


def _seed_blocking(session_factory, items: list[MemoryItem]) -> list[int]:
    """Sync seeding for the (sync) route tests."""

    async def _run() -> list[int]:
        async with _seeded(session_factory, items) as _session:
            return [item.id for item in items]

    return asyncio.run(_run())


def _manual(auth_client, content: str, category: str = "fact", confidence: float = 1.0) -> dict:
    response = auth_client.post(
        MEMORY_URL,
        json={"content": content, "category": category, "confidence": confidence},
    )
    assert response.status_code == 200, response.text
    return response.json()


# --------------------------------------------------- MODEL AND REPOSITORY


async def test_memory_item_can_be_created_with_all_fields(session_factory, owner) -> None:
    expires_at = utcnow_naive() + timedelta(days=3)
    item = _make_item(
        owner.id,
        "Rahil is a first-year B.Tech CSE student at SSTC Bhilai.",
        category="profile",
        source_type="document",
        source_id=42,
        source_detail="page 3",
        confidence=0.75,
        expires_at=expires_at,
    )

    async with _seeded(session_factory, [item]) as session:
        stored = await MemoryRepository().get_by_id(session, item.id)

    assert stored is not None
    assert stored.owner_id == owner.id
    assert stored.content.startswith("Rahil is a first-year")
    assert stored.category == "profile"
    assert stored.source_type == "document"
    assert stored.source_id == 42
    assert stored.source_detail == "page 3"
    assert stored.confidence == pytest.approx(0.75)
    assert stored.approval_state == "pending"
    assert stored.approved_at is None
    assert stored.expires_at is not None
    assert stored.embedding_status == "pending"


async def test_get_pending_returns_only_pending(session_factory, owner) -> None:
    pending = _make_item(owner.id, "Pending memory about a hobby.")
    approved = _make_item(
        owner.id,
        "Approved memory about a hobby.",
        approval_state="approved",
        approved_at=utcnow_naive(),
    )
    rejected = _make_item(
        owner.id,
        "Rejected memory about a hobby.",
        approval_state="rejected",
    )

    async with _seeded(session_factory, [pending, approved, rejected]) as session:
        rows = await MemoryRepository().get_pending(session, owner.id)

    ids = [row.id for row in rows]
    assert ids == [pending.id]
    assert approved.id not in ids
    assert rejected.id not in ids


async def test_get_approved_excludes_pending_and_rejected(session_factory, owner) -> None:
    approved = _make_item(
        owner.id,
        "Approved fact about Python packaging.",
        approval_state="approved",
        approved_at=utcnow_naive(),
    )
    pending = _make_item(owner.id, "Pending fact about Python packaging.")
    rejected = _make_item(
        owner.id,
        "Rejected fact about Python packaging.",
        approval_state="rejected",
    )

    async with _seeded(session_factory, [approved, pending, rejected]) as session:
        rows = await MemoryRepository().get_approved(session, owner.id)

    assert [row.id for row in rows] == [approved.id]


async def test_get_approved_excludes_expired(session_factory, owner) -> None:
    fresh = _make_item(
        owner.id,
        "Fresh temporary memory about exam dates.",
        approval_state="approved",
        approved_at=utcnow_naive(),
    )
    expired = _make_item(
        owner.id,
        "Expired temporary memory about exam dates.",
        category="temporary",
        approval_state="approved",
        approved_at=utcnow_naive(),
        expires_at=utcnow_naive() - timedelta(days=1),
    )

    async with _seeded(session_factory, [fresh, expired]) as session:
        rows = await MemoryRepository().get_approved(session, owner.id)

    assert [row.id for row in rows] == [fresh.id]


async def test_approve_sets_state_and_timestamp(session_factory, owner) -> None:
    item = _make_item(owner.id, "Rahil prefers short answers.")

    async with _seeded(session_factory, [item]) as session:
        repository = MemoryRepository()
        stored = await repository.get_by_id(session, item.id)
        await repository.approve(session, stored)
        await session.commit()

        refreshed = await repository.get_by_id(session, item.id)

    assert refreshed.approval_state == "approved"
    assert refreshed.approved_at is not None


async def test_reject_sets_state_and_keeps_row(session_factory, owner) -> None:
    item = _make_item(owner.id, "Rahil dislikes long meetings.")

    async with _seeded(session_factory, [item]) as session:
        repository = MemoryRepository()
        stored = await repository.get_by_id(session, item.id)
        await repository.reject(session, stored)
        await session.commit()

        refreshed = await repository.get_by_id(session, item.id)
        rows = await repository.get_by_owner(session, owner.id)

    assert refreshed.approval_state == "rejected"
    assert item.id in [row.id for row in rows]


async def test_search_approved_is_case_insensitive(session_factory, owner) -> None:
    item = _make_item(
        owner.id,
        "Rahil is a STUDENT at SSTC Bhilai.",
        approval_state="approved",
        approved_at=utcnow_naive(),
    )

    async with _seeded(session_factory, [item]) as session:
        repository = MemoryRepository()
        upper = await repository.search_approved(session, owner.id, "STUDENT")
        lower = await repository.search_approved(session, owner.id, "student")

    assert [row.id for row in upper] == [item.id]
    assert [row.id for row in lower] == [item.id]


async def test_search_approved_excludes_pending_and_rejected(session_factory, owner) -> None:
    approved = _make_item(
        owner.id,
        "Approved note about the Bhilai campus.",
        approval_state="approved",
        approved_at=utcnow_naive(),
    )
    pending = _make_item(owner.id, "Pending note about the Bhilai campus.")
    rejected = _make_item(
        owner.id,
        "Rejected note about the Bhilai campus.",
        approval_state="rejected",
    )

    async with _seeded(session_factory, [approved, pending, rejected]) as session:
        rows = await MemoryRepository().search_approved(session, owner.id, "Bhilai")

    assert [row.id for row in rows] == [approved.id]


async def test_get_by_id_and_owner_returns_none_for_wrong_owner(
    session_factory, owner
) -> None:
    item = _make_item(owner.id, "Owner-only memory about a project.")

    async with _seeded(session_factory, [item]) as session:
        repository = MemoryRepository()
        assert await repository.get_by_id_and_owner(session, item.id, owner.id) is not None
        assert await repository.get_by_id_and_owner(session, item.id, owner.id + 999) is None


# ---------------------------------------------------------------- ROUTES


def test_get_memory_returns_empty_list_for_new_owner(auth_client) -> None:
    response = auth_client.get(MEMORY_URL)

    assert response.status_code == 200
    assert response.json() == []


def test_post_memory_creates_approved_manual_item(auth_client) -> None:
    body = _manual(
        auth_client,
        "Rahil is a first-year B.Tech CSE student at SSTC Bhilai.",
        category="profile",
    )

    assert isinstance(body["id"], int)
    assert body["approval_state"] == "approved"
    assert body["source_type"] == "manual"
    assert body["approved_at"] is not None
    assert body["category"] == "profile"
    assert body["created_at"].endswith("Z")


def test_post_memory_with_invalid_category_returns_422(auth_client) -> None:
    response = auth_client.post(
        MEMORY_URL,
        json={"content": "Some content long enough to pass.", "category": "secrets"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_post_memory_with_empty_content_returns_422(auth_client) -> None:
    responses = [
        auth_client.post(MEMORY_URL, json={"content": "", "category": "fact"}),
        auth_client.post(MEMORY_URL, json={"content": "   ", "category": "fact"}),
    ]

    assert [response.status_code for response in responses] == [422, 422]


def test_get_pending_returns_pending_items(auth_client, owner, session_factory) -> None:
    pending = _make_item(owner.id, "Pending memory about a deadline.")
    approved = _make_item(
        owner.id,
        "Approved memory about a deadline.",
        approval_state="approved",
        approved_at=utcnow_naive(),
    )
    _seed_blocking(session_factory, [pending, approved])

    body = auth_client.get(f"{MEMORY_URL}/pending").json()

    assert [row["id"] for row in body] == [pending.id]
    assert body[0]["approval_state"] == "pending"


def test_get_memory_search_returns_matching_items(auth_client) -> None:
    created = _manual(auth_client, "Rahil uses pytest for backend testing.", category="preference")
    _manual(auth_client, "Rahil likes filter coffee in the morning.", category="preference")

    body = auth_client.get(f"{MEMORY_URL}/search", params={"q": "pytest"}).json()

    assert [row["id"] for row in body] == [created["id"]]


def test_approve_route_sets_approved(auth_client, owner, session_factory) -> None:
    item = _make_item(owner.id, "Pending memory about a laptop.")
    _seed_blocking(session_factory, [item])

    response = auth_client.patch(f"{MEMORY_URL}/{item.id}/approve")

    assert response.status_code == 200
    body = response.json()
    assert body["approval_state"] == "approved"
    assert body["approved_at"] is not None

    # Idempotent second call.
    again = auth_client.patch(f"{MEMORY_URL}/{item.id}/approve")
    assert again.status_code == 200
    assert again.json()["approval_state"] == "approved"


def test_reject_route_sets_rejected(auth_client, owner, session_factory) -> None:
    item = _make_item(owner.id, "Pending memory about a subscription.")
    _seed_blocking(session_factory, [item])

    response = auth_client.patch(f"{MEMORY_URL}/{item.id}/reject")

    assert response.status_code == 200
    assert response.json()["approval_state"] == "rejected"
    assert item.id in [row["id"] for row in auth_client.get(MEMORY_URL).json()]


def test_patch_updates_content_of_approved_item(auth_client) -> None:
    created = _manual(auth_client, "Rahil studies at SSTC.", category="profile")

    response = auth_client.patch(
        f"{MEMORY_URL}/{created['id']}",
        json={"content": "Rahil studies CSE at SSTC Bhilai.", "category": "fact"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["content"] == "Rahil studies CSE at SSTC Bhilai."
    assert body["category"] == "fact"


def test_patch_on_pending_item_returns_422(auth_client, owner, session_factory) -> None:
    item = _make_item(owner.id, "Pending memory about a side project.")
    _seed_blocking(session_factory, [item])

    response = auth_client.patch(f"{MEMORY_URL}/{item.id}", json={"content": "Changed text."})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert response.json()["error"]["message"] == "Cannot edit a non-approved memory item."


def test_delete_removes_item(auth_client) -> None:
    created = _manual(auth_client, "Rahil prefers dark mode interfaces.", category="preference")

    response = auth_client.delete(f"{MEMORY_URL}/{created['id']}")

    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert created["id"] not in [row["id"] for row in auth_client.get(MEMORY_URL).json()]


def test_delete_for_wrong_owner_returns_404(auth_client, session_factory) -> None:
    foreign = _make_item(999_999, "Foreign memory about nothing.")
    _seed_blocking(session_factory, [foreign])

    assert auth_client.delete(f"{MEMORY_URL}/{foreign.id}").status_code == 404
    assert auth_client.delete(f"{MEMORY_URL}/424242").status_code == 404


def test_unauthenticated_memory_routes_return_401(client, owner) -> None:
    responses = [
        client.get(MEMORY_URL),
        client.get(f"{MEMORY_URL}/pending"),
        client.get(f"{MEMORY_URL}/search", params={"q": "test"}),
        client.post(MEMORY_URL, json={"content": "x", "category": "fact"}),
        client.patch(f"{MEMORY_URL}/1/approve"),
        client.patch(f"{MEMORY_URL}/1/reject"),
        client.patch(f"{MEMORY_URL}/1", json={"content": "y"}),
        client.delete(f"{MEMORY_URL}/1"),
    ]

    assert [response.status_code for response in responses] == [401] * len(responses)


# ------------------------------------------------------------- EXTRACTION


@requires_ollama
async def test_extract_returns_list_for_real_conversation(session_factory, owner) -> None:
    messages = [
        {
            "role": "user",
            "content": "I am a first-year B.Tech CSE student at SSTC Bhilai.",
        },
        {"role": "assistant", "content": "Noted, thanks for telling me."},
    ]

    async with session_factory() as session:
        created = await extract_memory_candidates(1, messages, owner.id, session)

    assert isinstance(created, list)
    for item in created:
        assert item.owner_id == owner.id
        assert item.approval_state == "pending"
        assert item.source_type == "conversation"
        assert item.category in VALID_CATEGORIES


async def test_extract_with_malformed_json_returns_empty(
    session_factory, owner, monkeypatch
) -> None:
    async def _bad_json(self, *args, **kwargs):
        return {"content": "not json at all", "model": "llama3"}

    monkeypatch.setattr(OllamaProvider, "generate", _bad_json)

    async with session_factory() as session:
        created = await extract_memory_candidates(
            2, [{"role": "user", "content": "hello there"}], owner.id, session
        )
        rows = await MemoryRepository().get_by_owner(session, owner.id)

    assert created == []
    assert rows == []


async def test_extract_when_ollama_unavailable_returns_empty(
    session_factory, owner, monkeypatch
) -> None:
    async def _unavailable(self, *args, **kwargs):
        raise ServiceUnavailableError("Ollama is not reachable.")

    monkeypatch.setattr(OllamaProvider, "generate", _unavailable)

    async with session_factory() as session:
        created = await extract_memory_candidates(
            3, [{"role": "user", "content": "hello there"}], owner.id, session
        )

    assert created == []


async def test_extract_skips_invalid_categories(session_factory, owner, monkeypatch) -> None:
    async def _mixed(self, *args, **kwargs):
        return {
            "content": (
                '[{"content": "Rahil keeps meticulous notes.", '
                '"category": "secrets", "confidence": 0.9}, '
                '{"content": "Rahil reads technical books.", '
                '"category": "preference", "confidence": 0.8}]'
            ),
            "model": "llama3",
        }

    monkeypatch.setattr(OllamaProvider, "generate", _mixed)

    async with session_factory() as session:
        created = await extract_memory_candidates(
            4, [{"role": "user", "content": "hello there"}], owner.id, session
        )

    assert [item.content for item in created] == ["Rahil reads technical books."]
    assert created[0].approval_state == "pending"
    assert created[0].source_id == 4


# -------------------------------------------------------------- RETRIEVAL


async def test_get_relevant_memory_matches_keyword(session_factory, owner) -> None:
    item = _make_item(
        owner.id,
        "Rahil is a student at SSTC Bhilai.",
        approval_state="approved",
        approved_at=utcnow_naive(),
    )

    async with _seeded(session_factory, [item]) as session:
        results = await get_relevant_memory(owner.id, "Where is the student based?", session)

    assert [row["id"] for row in results] == [item.id]
    assert set(results[0]) == {"id", "content", "category", "confidence", "source_type"}


async def test_get_relevant_memory_returns_empty_when_no_match(session_factory, owner) -> None:
    item = _make_item(
        owner.id,
        "Rahil is a student at SSTC Bhilai.",
        approval_state="approved",
        approved_at=utcnow_naive(),
    )

    async with _seeded(session_factory, [item]) as session:
        results = await get_relevant_memory(owner.id, "zebra xylophone", session)

    assert results == []


async def test_build_memory_context_empty_without_memory(session_factory, owner) -> None:
    async with session_factory() as session:
        context = await build_memory_context(owner.id, "anything at all", session)

    assert context == ""


async def test_build_memory_context_formats_items(session_factory, owner) -> None:
    item = _make_item(
        owner.id,
        "Rahil is a student at SSTC Bhilai.",
        category="profile",
        approval_state="approved",
        approved_at=utcnow_naive(),
    )

    async with _seeded(session_factory, [item]) as session:
        context = await build_memory_context(owner.id, "Tell me about the student.", session)

    assert context.startswith("Relevant context from memory:")
    assert "- [profile] Rahil is a student at SSTC Bhilai." in context


# ------------------------------------------------- ORCHESTRATOR INTEGRATION


@requires_ollama
def test_chat_turn_leaves_pending_endpoint_usable(auth_client) -> None:
    created = auth_client.post(
        "/api/v1/conversations", json={"title": "Memory extraction live"}
    ).json()

    chat = auth_client.post(
        f"/api/v1/conversations/{created['id']}/chat",
        json={
            "message": "I am a first-year B.Tech CSE student at SSTC Bhilai.",
            "stream": False,
        },
    )

    assert chat.status_code == 200
    pending = auth_client.get(f"{MEMORY_URL}/pending")
    assert pending.status_code == 200
    assert isinstance(pending.json(), list)


async def test_orchestrator_injects_memory_context(
    session_factory, owner, monkeypatch
) -> None:
    captured: dict = {}

    async def _generate(self, messages, *args, **kwargs):
        captured["messages"] = messages
        return {
            "content": "You are a student at SSTC Bhilai.",
            "model": "llama3",
            "finish_reason": "stop",
            "tool_calls": None,
            "prompt_tokens": 10,
            "completion_tokens": 8,
            "latency_ms": 12,
        }

    async def _ready(self, model_name: str) -> bool:
        return True

    async def _context(owner_id: int, query: str, db_session) -> str:
        return "Relevant context from memory:\n- [profile] Injected fixed fact."

    async def _no_candidates(*args, **kwargs):
        return []

    monkeypatch.setattr(OllamaProvider, "generate", _generate)
    monkeypatch.setattr(OllamaProvider, "check_model_available", _ready)
    monkeypatch.setattr(orchestrator_module, "build_memory_context", _context)
    monkeypatch.setattr(orchestrator_module, "extract_memory_candidates", _no_candidates)

    async with session_factory() as session:
        result = await ChatOrchestrator().chat(
            session, owner.id, None, "What do you know about me?"
        )

    system_message = captured["messages"][0]
    assert system_message["role"] == "system"
    assert "Injected fixed fact." in system_message["content"]
    assert result["content"] == "You are a student at SSTC Bhilai."


async def test_orchestrator_extraction_failure_does_not_break_chat(
    session_factory, owner, monkeypatch
) -> None:
    async def _generate(self, messages, *args, **kwargs):
        return {
            "content": "ok",
            "model": "llama3",
            "finish_reason": "stop",
            "tool_calls": None,
            "prompt_tokens": 1,
            "completion_tokens": 1,
            "latency_ms": 3,
        }

    async def _ready(self, model_name: str) -> bool:
        return True

    async def _boom(*args, **kwargs):
        raise RateLimitError("extraction exploded")

    monkeypatch.setattr(OllamaProvider, "generate", _generate)
    monkeypatch.setattr(OllamaProvider, "check_model_available", _ready)
    monkeypatch.setattr(orchestrator_module, "extract_memory_candidates", _boom)

    async with session_factory() as session:
        result = await ChatOrchestrator().chat(
            session, owner.id, None, "I am a student at SSTC Bhilai."
        )

    assert result["content"] == "ok"
