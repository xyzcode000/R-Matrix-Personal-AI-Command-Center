"""Chat fast path: simple messages skip retrieval and extra model calls."""

from __future__ import annotations

import pytest

from app.core.errors import ServiceUnavailableError
from app.models import Document, DocumentChunk
from app.repositories.documents import DocumentRepository, DocumentChunkRepository
from app.services.ai import orchestrator as orchestrator_module
from app.services.ai.ollama_provider import OllamaProvider
from app.services.ai.orchestrator import (
    ChatOrchestrator,
    is_lightweight_message,
    should_extract_memory,
)
from app.services.documents.retrieval import build_document_context


def test_simple_greetings_are_lightweight() -> None:
    for text in ("Hi", "hello!", "How are you?", "Good morning.", "Thanks.", "thank you so much"):
        assert is_lightweight_message(text), text


def test_real_questions_are_not_lightweight() -> None:
    for text in (
        "What is the total due on my electricity bill?",
        "I am a student at SSTC Bhilai.",
        "Explain why the sky is blue.",
    ):
        assert not is_lightweight_message(text), text


def test_memory_extraction_only_for_personal_facts() -> None:
    assert should_extract_memory("I am a first-year B.Tech CSE student at SSTC Bhilai.")
    assert should_extract_memory("Remember that my favourite project is Atlas.")
    assert not should_extract_memory("Hi")
    assert not should_extract_memory("What is the total due on my electricity bill?")
    assert not should_extract_memory("What is the name of my favourite project?")


async def test_simple_message_skips_retrieval_and_extraction(
    session_factory, owner, monkeypatch
) -> None:
    called: list[str] = []

    async def _generate(self, messages, *args, **kwargs):
        return {
            "content": "Hello!",
            "model": "llama3",
            "finish_reason": "stop",
            "tool_calls": None,
            "prompt_tokens": 1,
            "completion_tokens": 1,
            "latency_ms": 1,
        }

    async def _ready(self, model_name: str) -> bool:
        return True

    async def _context(*args, **kwargs) -> str:
        called.append("context")
        return "should not be used"

    async def _extract(*args, **kwargs):
        called.append("extract")
        return []

    monkeypatch.setattr(OllamaProvider, "generate", _generate)
    monkeypatch.setattr(OllamaProvider, "check_model_available", _ready)
    monkeypatch.setattr(orchestrator_module, "build_memory_context", _context)
    monkeypatch.setattr(orchestrator_module, "build_document_context", _context)
    monkeypatch.setattr(orchestrator_module, "extract_memory_candidates", _extract)

    async with session_factory() as session:
        result = await ChatOrchestrator().chat(session, owner.id, None, "Hi")

    assert result["content"] == "Hello!"
    assert called == []


async def test_empty_vault_does_not_call_embedding_model(
    session_factory, owner, monkeypatch
) -> None:
    async def _embed(self, *args, **kwargs):
        raise AssertionError("embedding model must not be called for an empty vault")

    monkeypatch.setattr(OllamaProvider, "embed", _embed)

    async with session_factory() as session:
        context = await build_document_context(owner.id, "What does my bill say?", session)

    assert context == ""


async def test_document_without_vectors_uses_keyword_search_not_embedding(
    session_factory, owner, monkeypatch
) -> None:
    async def _embed(self, *args, **kwargs):
        raise AssertionError("embedding model must not be called without vectors")

    monkeypatch.setattr(OllamaProvider, "embed", _embed)

    async with session_factory() as session:
        document = Document(
            owner_id=owner.id,
            filename="bill.txt",
            display_name="bill.txt",
            mime_type="text/plain",
            file_size=10,
            checksum="b" * 64,
            storage_path="",
            status="ready",
            page_count=1,
            chunk_count=1,
        )
        await DocumentRepository().create(session, document)
        chunk = DocumentChunk(
            document_id=document.id,
            owner_id=owner.id,
            page_number=1,
            chunk_index=0,
            content="Total due is 4,250 rupees.",
            char_count=26,
            index_status="indexed",
        )
        await DocumentChunkRepository().create(session, chunk)
        await session.commit()

        context = await build_document_context(owner.id, "What is the total due?", session)

    assert "Total due is 4,250 rupees." in context


async def test_empty_non_streaming_reply_raises_clear_error(
    session_factory, owner, monkeypatch
) -> None:
    async def _generate(self, messages, *args, **kwargs):
        return {
            "content": "   ",
            "model": "llama3",
            "finish_reason": "stop",
            "tool_calls": None,
            "prompt_tokens": 1,
            "completion_tokens": 0,
            "latency_ms": 1,
        }

    async def _ready(self, model_name: str) -> bool:
        return True

    monkeypatch.setattr(OllamaProvider, "generate", _generate)
    monkeypatch.setattr(OllamaProvider, "check_model_available", _ready)

    async with session_factory() as session:
        with pytest.raises(ServiceUnavailableError, match="empty response"):
            await ChatOrchestrator().chat(session, owner.id, None, "Hi")


async def test_empty_streaming_reply_emits_error_event(
    session_factory, owner, monkeypatch
) -> None:
    async def _stream(self, messages, *args, **kwargs):
        yield "[DONE]"

    async def _ready(self, model_name: str) -> bool:
        return True

    async def _noop(*args, **kwargs):
        return []

    monkeypatch.setattr(OllamaProvider, "stream", _stream)
    monkeypatch.setattr(OllamaProvider, "check_model_available", _ready)
    monkeypatch.setattr(orchestrator_module, "extract_memory_candidates", _noop)

    async with session_factory() as session:
        source = await ChatOrchestrator().chat(
            session, owner.id, None, "Hi", stream=True, session_factory=session_factory
        )
        chunks = [chunk async for chunk in source]

    assert chunks == ["[ERROR: The local model returned an empty response. Try again.]"]
