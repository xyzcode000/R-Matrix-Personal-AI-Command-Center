"""GZip for JSON only: a stream must keep its chunk count and first-chunk time."""

from __future__ import annotations

import asyncio
import json

import pytest
from sqlalchemy import select

from app.core.security import hash_otp
from app.models import OTPChallenge
from app.services.ai.orchestrator import ChatOrchestrator

TASKS_URL = "/api/v1/tasks"
CONVERSATIONS_URL = "/api/v1/conversations"
TEST_USERNAME = "owner"
TEST_PASSWORD = "test-owner-password-2026"
OTP_CODE = "998877"


@pytest.fixture
def auth_client(client, owner, session_factory):
    start = client.post(
        "/api/v1/auth/login",
        json={"username": TEST_USERNAME, "password": TEST_PASSWORD},
    )
    assert start.status_code == 200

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
        json={"challenge_id": start.json()["challenge_id"], "otp_code": OTP_CODE},
    )
    assert verified.status_code == 200
    return client


def _seed_tasks(client, count: int = 30) -> None:
    for index in range(count):
        response = client.post(
            TASKS_URL,
            json={
                "title": f"Compression task {index}",
                "description": "Detail that makes the JSON body large enough. " * 4,
            },
        )
        assert response.status_code == 200


def test_large_json_is_gzipped(auth_client) -> None:
    _seed_tasks(auth_client)

    plain = auth_client.get(TASKS_URL, headers={"Accept-Encoding": "identity"})
    compressed = auth_client.get(TASKS_URL, headers={"Accept-Encoding": "gzip"})

    assert len(plain.content) > 1024
    assert "content-encoding" not in plain.headers
    assert compressed.headers["content-encoding"] == "gzip"
    # The wire size is the compressed one; httpx decoded the body for us.
    assert int(compressed.headers["content-length"]) < len(plain.content)
    assert json.loads(compressed.content) == json.loads(plain.content)
    # CORS is still the outermost layer for a compressed response.
    assert compressed.headers["access-control-allow-origin"]


def test_small_json_is_not_gzipped(auth_client) -> None:
    response = auth_client.get("/health", headers={"Accept-Encoding": "gzip"})

    assert response.status_code == 200
    assert "content-encoding" not in response.headers


def test_event_stream_is_not_compressed_or_buffered(auth_client, monkeypatch) -> None:
    async def _fake_chat(
        self,  # noqa: ANN001
        db_session,  # noqa: ANN001
        owner_id,  # noqa: ANN001
        conversation_id,  # noqa: ANN001
        message,  # noqa: ANN001
        model=None,
        stream=False,
        session_factory=None,
    ):
        async def _source():
            for index in range(6):
                yield f"chunk-{index}"

        return _source()

    monkeypatch.setattr(ChatOrchestrator, "chat", _fake_chat)
    created = auth_client.post(CONVERSATIONS_URL, json={"title": "Stream test"}).json()

    with auth_client.stream(
        "POST",
        f"{CONVERSATIONS_URL}/{created['id']}/chat",
        json={"message": "hello", "stream": True},
        headers={"Accept-Encoding": "gzip"},
    ) as response:
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]
        assert "content-encoding" not in response.headers
        # Proxies must not gzip-buffer the stream either.
        assert "no-transform" in response.headers["cache-control"]
        body = "".join(response.iter_text())

    # Every chunk arrived, in order, uncompressed.
    assert [f"data: chunk-{index}" for index in range(6)] == [
        line for line in body.splitlines() if line.startswith("data: ")
    ]
