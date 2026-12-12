from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select

from app.core.security import hash_otp
from app.models import ChunkEmbedding, Document, DocumentChunk, OTPChallenge
from app.repositories.documents import (
    ChunkEmbeddingRepository,
    DocumentChunkRepository,
    DocumentRepository,
)
from app.services.documents.chunker import chunk_pages
from app.services.documents.indexing import index_chunks
from app.services.documents.retrieval import search_documents
from tests.support import wait_until_processed

DOCS_URL = "/api/v1/documents"
TEST_USERNAME = "owner"
TEST_PASSWORD = "test-owner-password-2026"
OTP_CODE = "135790"

# A tiny stand-in for a real embedding model: four concepts, one dimension
# each. "Valid upto" and "expire" land on the same dimension, which is exactly
# what keyword search cannot do.
CONCEPTS = (
    ("licence", ("licence", "license")),
    ("expiry", ("expire", "expiry", "valid upto", "valid until")),
    ("vehicle", ("car", "vehicle", "registration")),
    ("passport", ("passport",)),
)


def fake_embed(text: str) -> list[float]:
    lowered = (text or "").lower()
    return [
        1.0 if any(term in lowered for term in terms) else 0.0
        for _name, terms in CONCEPTS
    ]


@pytest.fixture
def fake_embeddings(monkeypatch):
    """Replace the Ollama embedding call with the deterministic table above."""

    async def _embed(self, texts, model=None, timeout=120.0):
        return [fake_embed(text) for text in texts]

    from app.services.ai.ollama_provider import OllamaProvider

    monkeypatch.setattr(OllamaProvider, "embed", _embed)


@pytest.fixture
def auth_client(client, owner, session_factory):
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


def _make_document(owner_id: int, filename: str, display_name: str) -> Document:
    return Document(
        owner_id=owner_id,
        filename=filename,
        display_name=display_name,
        mime_type="text/plain",
        file_size=100,
        checksum="a" * 64,
        storage_path="",
        status="ready",
        page_count=1,
        chunk_count=1,
    )


def _make_chunk(
    document_id: int,
    owner_id: int,
    content: str,
    index: int = 0,
    page: int = 1,
    from_ocr: bool | None = None,
) -> DocumentChunk:
    return DocumentChunk(
        document_id=document_id,
        owner_id=owner_id,
        page_number=page,
        chunk_index=index,
        content=content,
        char_count=len(content),
        index_status="indexed",
        from_ocr=from_ocr,
    )


def _upload(client, name: str, content: bytes, display_name: str | None = None):
    """Upload a file and return the document once its job finished.

    The upload answers 202 while extraction runs in the background, so this
    waits for the final state instead of reading a half-built document.
    """
    response = client.post(
        f"{DOCS_URL}/upload",
        files={"file": (name, content, "text/plain")},
        data={"display_name": display_name} if display_name else None,
    )
    if response.status_code != 202:
        return response
    return wait_until_processed(client, response.json()["id"])


async def _embedding_count(session_factory) -> int:
    async with session_factory() as session:
        result = await session.execute(select(ChunkEmbedding))
        return len(result.scalars().all())


# ------------------------------------------------------------------ SEARCH


async def test_semantic_search_matches_without_shared_words(
    session_factory, owner, fake_embeddings
) -> None:
    document = _make_document(owner.id, "licence.txt", "Driving licence")

    async with session_factory() as session:
        await DocumentRepository().create(session, document)
        expiry = _make_chunk(
            document.id, owner.id, "Valid upto 05 Aug 2031.", 0, page=2
        )
        other = _make_chunk(document.id, owner.id, "Nothing here about transport.", 1)
        await DocumentChunkRepository().create(session, expiry)
        await DocumentChunkRepository().create(session, other)
        document.chunk_count = 2
        await session.commit()

        await index_chunks(session, owner.id, document.display_name, [expiry, other])
        results = await search_documents(
            owner.id, "When does my licence expire?", session
        )

    assert results.mode == "hybrid"
    assert results
    assert results[0]["chunk_id"] == expiry.id
    assert results[0]["match_type"] == "semantic"
    assert results[0]["page_number"] == 2
    assert results[0]["score"] > 0
    assert set(results[0]) == {
        "chunk_id",
        "document_id",
        "document_name",
        "page_number",
        "chunk_index",
        "content",
        "section_hint",
        "score",
        "from_ocr",
        "match_type",
    }


async def test_search_falls_back_to_keyword_and_says_so(
    session_factory, owner
) -> None:
    # The autouse fixture makes embed() raise, like Ollama being offline.
    document = _make_document(owner.id, "notes.txt", "Notes")

    async with session_factory() as session:
        await DocumentRepository().create(session, document)
        chunk = _make_chunk(document.id, owner.id, "The licence renewal is due.", 0)
        await DocumentChunkRepository().create(session, chunk)
        await session.commit()

        results = await search_documents(owner.id, "licence renewal", session)

    assert results.mode == "keyword"
    assert results
    assert results[0]["match_type"] == "keyword"
    assert results[0]["score"] >= 1


async def test_search_respects_owner_and_document_filter(
    session_factory, owner, fake_embeddings
) -> None:
    first = _make_document(owner.id, "first.txt", "First")
    second = _make_document(owner.id, "second.txt", "Second")

    async with session_factory() as session:
        await DocumentRepository().create(session, first)
        await DocumentRepository().create(session, second)
        one = _make_chunk(first.id, owner.id, "Valid upto 01 Jan 2030.", 0)
        two = _make_chunk(second.id, owner.id, "Valid upto 02 Feb 2031.", 0)
        await DocumentChunkRepository().create(session, one)
        await DocumentChunkRepository().create(session, two)
        await session.commit()

        await index_chunks(session, owner.id, first.display_name, [one])
        await index_chunks(session, owner.id, second.display_name, [two])

        filtered = await search_documents(
            owner.id, "licence expiry date", session, document_ids=[second.id]
        )
        other_owner = await search_documents(999, "licence expiry date", session)

    assert [row["document_id"] for row in filtered] == [second.id]
    assert other_owner == []


# --------------------------------------------------------------- INDEXING


def test_upload_reports_semantic_pending_without_embeddings(auth_client) -> None:
    created = _upload(auth_client, "pending.txt", b"Hello world from the vault.")
    assert created.status_code == 200
    document_id = created.json()["id"]

    detail = auth_client.get(f"{DOCS_URL}/{document_id}").json()

    assert detail["status"] == "ready"
    assert detail["semantic_index"] == "pending"
    assert detail["has_ocr"] is False


def test_upload_stores_vectors_when_embeddings_work(
    auth_client, fake_embeddings
) -> None:
    created = _upload(
        auth_client, "ready.txt", b"Driving licence valid upto 05 Aug 2031."
    ).json()

    listed = auth_client.get(DOCS_URL).json()

    assert created["status"] == "ready"
    row = next(item for item in listed if item["id"] == created["id"])
    assert row["semantic_index"] == "ready"


def test_reindex_embeds_chunks_that_have_no_vector(
    auth_client, session_factory, fake_embeddings
) -> None:
    created = _upload(
        auth_client, "old.txt", b"Passport number is X1234567 and it is valid."
    ).json()
    # Upload already embedded with the fake model; drop the vectors to simulate
    # a document indexed before M9.5.
    asyncio.run(_clear_vectors(session_factory))

    before = auth_client.get(f"{DOCS_URL}/{created['id']}").json()
    response = auth_client.post(f"{DOCS_URL}/reindex")
    after = auth_client.get(f"{DOCS_URL}/{created['id']}").json()

    assert before["semantic_index"] == "pending"
    assert response.status_code == 200
    body = response.json()
    assert body["embedded"] == created["chunk_count"]
    assert body["failed"] == 0
    assert after["semantic_index"] == "ready"


def test_reindex_with_embeddings_down_reports_failure(auth_client) -> None:
    created = _upload(auth_client, "down.txt", b"Nothing to embed here at all.").json()

    response = auth_client.post(f"{DOCS_URL}/reindex")

    assert response.status_code == 200
    body = response.json()
    assert body["embedded"] == 0
    assert body["failed"] == created["chunk_count"]


def test_delete_document_removes_vectors(
    auth_client, session_factory, fake_embeddings
) -> None:
    created = _upload(auth_client, "gone.txt", b"Delete me and my vectors.").json()
    assert asyncio.run(_embedding_count(session_factory)) >= 1

    response = auth_client.delete(f"{DOCS_URL}/{created['id']}")

    assert response.status_code == 200
    assert asyncio.run(_embedding_count(session_factory)) == 0


# -------------------------------------------------------------------- OCR


def test_chunker_copies_ocr_flag_to_chunks() -> None:
    pages = [
        {"page": 1, "text": "Scanned text from a paper form.", "ocr": True},
        {"page": 2, "text": "Real text from the PDF layer.", "ocr": False},
        {"page": 3, "text": "Old page with no flag."},
    ]

    chunks = chunk_pages(pages, document_id=1, owner_id=1)

    assert [chunk.from_ocr for chunk in chunks] == [True, False, None]


async def test_has_ocr_reported_per_document(session_factory, owner) -> None:
    scanned = _make_document(owner.id, "scan.pdf", "Scanned form")
    plain = _make_document(owner.id, "plain.pdf", "Plain file")
    legacy = _make_document(owner.id, "legacy.pdf", "Legacy file")

    async with session_factory() as session:
        for document in (scanned, plain, legacy):
            await DocumentRepository().create(session, document)
        await DocumentChunkRepository().create(
            session, _make_chunk(scanned.id, owner.id, "scanned words", 0, from_ocr=True)
        )
        await DocumentChunkRepository().create(
            session, _make_chunk(plain.id, owner.id, "digital words", 0, from_ocr=False)
        )
        await DocumentChunkRepository().create(
            session, _make_chunk(legacy.id, owner.id, "old words", 0, from_ocr=None)
        )
        await session.commit()

        flags = await DocumentChunkRepository().ocr_flags_by_document(
            session, owner.id, [scanned.id, plain.id, legacy.id]
        )

    assert flags[scanned.id] is True
    assert flags[plain.id] is False
    assert flags[legacy.id] is None


async def test_vector_upsert_is_unique_per_model(session_factory, owner) -> None:
    document = _make_document(owner.id, "vec.txt", "Vector doc")

    async with session_factory() as session:
        await DocumentRepository().create(session, document)
        chunk = _make_chunk(document.id, owner.id, "Some text to embed.", 0)
        await DocumentChunkRepository().create(session, chunk)
        await session.commit()

        repository = ChunkEmbeddingRepository()
        await repository.upsert(session, chunk.id, owner.id, "model-a", 2, b"\x00" * 8)
        await repository.upsert(session, chunk.id, owner.id, "model-a", 2, b"\x01" * 8)
        await repository.upsert(session, chunk.id, owner.id, "model-b", 2, b"\x02" * 8)
        await session.commit()

        rows = (await session.execute(select(ChunkEmbedding))).scalars().all()

    assert len(rows) == 2
    assert {row.model for row in rows} == {"model-a", "model-b"}


async def _clear_vectors(session_factory) -> None:
    async with session_factory() as session:
        rows = (await session.execute(select(ChunkEmbedding))).scalars().all()
        for row in rows:
            await session.delete(row)
        await session.commit()
