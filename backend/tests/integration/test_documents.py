from __future__ import annotations

import asyncio
import io
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import ValidationError
from app.core.security import hash_otp
from app.models import Document, DocumentChunk, OTPChallenge
from app.repositories.documents import DocumentChunkRepository, DocumentRepository
from app.services.documents import storage as storage_module
from app.services.documents.chunker import CHUNK_OVERLAP, CHUNK_SIZE, chunk_pages
from app.services.documents.extractors import (
    extract_docx,
    extract_image,
    extract_pdf,
    extract_pptx,
    extract_text,
    extract_xlsx,
    get_extractor,
    tesseract_available,
)
from app.services.documents.retrieval import (
    build_document_context,
    search_documents,
)
from app.services.documents.storage import (
    compute_checksum,
    get_storage_path,
    save_upload,
)
from tests.support import wait_until_processed

settings = get_settings()

TEST_USERNAME = "owner"
TEST_PASSWORD = "test-owner-password-2026"
OTP_CODE = "135790"

DOCS_URL = "/api/v1/documents"


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    """Keep every test's files inside its own tmp directory."""
    monkeypatch.setattr(
        storage_module.settings, "file_storage_root", str(tmp_path / "file_storage")
    )
    return tmp_path / "file_storage"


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


@pytest.fixture(scope="module")
def sample_txt_bytes() -> bytes:
    return b"Hello world. This is a test document."


@pytest.fixture(scope="module")
def sample_pdf_bytes() -> bytes:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page()
    page.insert_text(
        (72, 100),
        "R Matrix test document about FastAPI and Ollama inference.",
        fontsize=12,
    )
    content = document.tobytes()
    document.close()
    return content


@pytest.fixture(scope="module")
def sample_docx_bytes() -> bytes:
    from docx import Document as make_docx

    document = make_docx()
    document.add_heading("Project overview", level=1)
    document.add_paragraph("R Matrix runs FastAPI locally with Ollama.")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _make_document(owner_id: int, filename: str = "notes.txt", **overrides) -> Document:
    values = {
        "owner_id": owner_id,
        "filename": filename,
        "display_name": filename,
        "mime_type": "text/plain",
        "file_size": 10,
        "checksum": "a" * 64,
        "storage_path": "C:/tmp/notes.txt",
        "status": "ready",
    }
    values.update(overrides)
    return Document(**values)


def _make_chunk(
    document_id: int,
    owner_id: int,
    content: str = "Rahil uses FastAPI and Ollama for local inference.",
    chunk_index: int = 0,
    **overrides,
) -> DocumentChunk:
    values = {
        "document_id": document_id,
        "owner_id": owner_id,
        "page_number": 1,
        "chunk_index": chunk_index,
        "content": content,
        "char_count": len(content),
        "section_hint": None,
        "index_status": "indexed",
    }
    values.update(overrides)
    return DocumentChunk(**values)


@asynccontextmanager
async def _seeded(session_factory, documents, chunks=()):
    """Persist documents (and optionally chunks) then yield a session."""
    async with session_factory() as session:
        document_repository = DocumentRepository()
        chunk_repository = DocumentChunkRepository()
        for document in documents:
            await document_repository.create(session, document)
        for chunk in chunks:
            await chunk_repository.create(session, chunk)
        await session.commit()
        yield session


def _upload(
    auth_client,
    filename: str,
    content: bytes,
    display_name: str | None = None,
    content_type: str = "application/octet-stream",
):
    """Upload a file and return the finished document.

    M9.7 moved extraction into a durable job, so the upload answers 202 and the
    text arrives later. A test that expects text waits for the end state. A
    rejected upload (422) is returned unchanged, because no job was queued.
    """
    data = {"display_name": display_name} if display_name else None
    response = auth_client.post(
        f"{DOCS_URL}/upload",
        files={"file": (filename, content, content_type)},
        data=data,
    )
    if response.status_code != 202:
        return response
    return wait_until_processed(auth_client, response.json()["id"])


# ---------------------------------------------------------------- STORAGE


def test_get_storage_path_has_no_traversal() -> None:
    path = get_storage_path(5, 9, "../../etc/passwd.txt")

    assert path.parent.name == "owner_5"
    assert path.name == "9_passwd.txt"
    assert ".." not in path.name
    assert "/" not in path.name
    assert "\\" not in path.name


def test_get_storage_path_sanitises_windows_separators() -> None:
    path = get_storage_path(1, 2, "C:\\Users\\evil\\report.pdf")

    assert path.name == "2_report.pdf"
    assert path.parent.name == "owner_1"


def test_compute_checksum_returns_sha256_hex() -> None:
    digest = compute_checksum(b"abc")

    assert len(digest) == 64
    assert digest == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


async def test_save_upload_rejects_disallowed_extension(isolated_storage) -> None:
    with pytest.raises(ValidationError) as error:
        await save_upload(1, 1, "payload.exe", b"MZ")

    assert error.value.message == "File type not allowed."


async def test_save_upload_rejects_oversized_content(
    isolated_storage, monkeypatch
) -> None:
    monkeypatch.setattr(storage_module, "MAX_FILE_SIZE_BYTES", 10)

    with pytest.raises(ValidationError) as error:
        await save_upload(1, 2, "notes.txt", b"x" * 20)

    assert "limit" in error.value.message


async def test_save_upload_writes_file_and_checksum(isolated_storage) -> None:
    path, checksum = await save_upload(3, 4, "notes.txt", b"hello vault")

    assert path.exists()
    assert path.read_bytes() == b"hello vault"
    assert checksum == compute_checksum(b"hello vault")
    assert path.parent.name == "owner_3"


# ------------------------------------------------------------- EXTRACTORS


def test_extract_text_returns_content(tmp_path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("Hello world.\n\nThis is a test document.", encoding="utf-8")

    pages = extract_text(path)

    assert pages[0]["page"] == 1
    assert "Hello world." in pages[0]["text"]
    assert "\n\n" in pages[0]["text"]


def test_extract_text_falls_back_to_latin1(tmp_path) -> None:
    path = tmp_path / "latin.txt"
    path.write_bytes("café résumé".encode("latin-1"))

    pages = extract_text(path)

    assert "caf" in pages[0]["text"]


def test_extract_pdf_returns_pages(tmp_path, sample_pdf_bytes) -> None:
    path = tmp_path / "sample.pdf"
    path.write_bytes(sample_pdf_bytes)

    pages = extract_pdf(path)

    assert len(pages) >= 1
    assert pages[0]["page"] == 1


def test_extract_pdf_reads_digital_text(tmp_path, sample_pdf_bytes) -> None:
    path = tmp_path / "sample.pdf"
    path.write_bytes(sample_pdf_bytes)

    pages = extract_pdf(path)
    text = " ".join(page["text"] for page in pages)

    assert "FastAPI" in text
    assert "Ollama" in text


def test_extract_docx_returns_heading_and_body(tmp_path, sample_docx_bytes) -> None:
    path = tmp_path / "sample.docx"
    path.write_bytes(sample_docx_bytes)

    pages = extract_docx(path)

    assert pages[0]["page"] == 1
    assert "FastAPI" in pages[0]["text"]
    assert pages[0]["section_hint"] == "Project overview"


def test_extract_docx_missing_file_returns_empty(tmp_path) -> None:
    assert extract_docx(tmp_path / "missing.docx") == []


def test_extract_xlsx_returns_sheet_pages(tmp_path) -> None:
    import openpyxl

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Budget"
    sheet["A1"] = "Item"
    sheet["B1"] = 420
    sheet["A2"] = "Hosting"
    sheet["B2"] = 99
    path = tmp_path / "budget.xlsx"
    workbook.save(path)
    workbook.close()

    pages = extract_xlsx(path)

    assert len(pages) == 1
    assert pages[0]["page"] == 1
    assert pages[0]["section_hint"] == "Budget"
    assert "Hosting" in pages[0]["text"]
    assert "\t" in pages[0]["text"]


def test_extract_xlsx_skips_empty_sheets(tmp_path) -> None:
    import openpyxl

    workbook = openpyxl.Workbook()
    workbook.active["A1"] = "Only sheet has data"
    workbook.create_sheet("Empty")
    path = tmp_path / "mixed.xlsx"
    workbook.save(path)
    workbook.close()

    pages = extract_xlsx(path)

    assert len(pages) == 1
    assert "Only sheet has data" in pages[0]["text"]


def test_extract_pptx_returns_slide_pages(tmp_path) -> None:
    from pptx import Presentation
    from pptx.util import Inches

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    textbox = slide.shapes.add_textbox(
        Inches(1), Inches(1), Inches(4), Inches(1)
    )
    textbox.text_frame.text = "Roadmap for R Matrix"
    path = tmp_path / "deck.pptx"
    presentation.save(path)

    pages = extract_pptx(path)

    assert len(pages) >= 1
    assert pages[0]["page"] == 1
    assert "Roadmap" in pages[0]["text"]
    assert pages[0]["section_hint"] == "Roadmap for R Matrix"


def test_get_extractor_maps_known_mime_types() -> None:
    assert get_extractor("application/pdf", None) is extract_pdf
    assert get_extractor("text/plain", None) is extract_text
    assert get_extractor("text/markdown", None) is extract_text
    assert get_extractor("text/csv", None) is extract_text
    assert get_extractor("image/png", None) is extract_image
    assert get_extractor("image/jpeg", None) is extract_image
    assert (
        get_extractor(
            "application/vnd.openxmlformats-officedocument."
            "wordprocessingml.document",
            None,
        )
        is extract_docx
    )
    assert (
        get_extractor(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet",
            None,
        )
        is extract_xlsx
    )
    assert (
        get_extractor(
            "application/vnd.openxmlformats-officedocument."
            "presentationml.presentation",
            None,
        )
        is extract_pptx
    )


def test_get_extractor_falls_back_for_unknown_text_type() -> None:
    assert get_extractor("text/x-custom", None) is extract_text


def test_get_extractor_returns_none_for_unsupported_type() -> None:
    assert get_extractor("application/x-msdownload", None) is None


@pytest.mark.skipif(not tesseract_available(), reason="Tesseract is not installed")
def test_extract_image_runs_ocr(tmp_path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (520, 160), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=56)
    draw.text((24, 40), "RMATRIX", fill="black", font=font)
    path = tmp_path / "scan.png"
    image.save(path)

    pages = extract_image(path)

    assert pages[0]["page"] == 1
    assert "RMATRIX" in pages[0]["text"].replace(" ", "").upper()
    assert pages[0]["section_hint"] is None


def test_extract_pdf_missing_file_returns_no_pages(tmp_path) -> None:
    assert extract_pdf(tmp_path / "missing.pdf") == []


# ---------------------------------------------------------------- CHUNKER


def test_chunk_pages_short_text_is_one_chunk() -> None:
    chunks = chunk_pages(
        [{"page": 1, "text": "Short text about R Matrix.", "section_hint": None}],
        1,
        1,
    )

    assert len(chunks) == 1
    assert chunks[0].chunk_index == 0
    assert chunks[0].page_number == 1
    assert chunks[0].char_count == len(chunks[0].content)
    assert chunks[0].index_status == "pending"


def test_chunk_pages_long_text_produces_multiple_chunks() -> None:
    paragraph = "This sentence explains document chunking and grounded retrieval. "
    text = "\n\n".join([paragraph * 8] * 3)

    chunks = chunk_pages([{"page": 1, "text": text, "section_hint": None}], 1, 1)

    assert len(chunks) > 1
    assert all(chunk.char_count <= CHUNK_SIZE for chunk in chunks)


def test_consecutive_chunks_share_overlap() -> None:
    paragraph = "Retrieval keeps context across chunk boundaries in the vault. "
    text = "\n\n".join([paragraph * 9] * 3)

    chunks = chunk_pages([{"page": 1, "text": text, "section_hint": None}], 1, 1)

    assert len(chunks) >= 2
    assert chunks[0].content[-CHUNK_OVERLAP:] == chunks[1].content[:CHUNK_OVERLAP]


def test_chunk_index_increases_across_pages() -> None:
    text = "Word " * 400

    chunks = chunk_pages(
        [
            {"page": 1, "text": text, "section_hint": "First"},
            {"page": 2, "text": text, "section_hint": "Second"},
        ],
        1,
        1,
    )

    assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))
    assert chunks[0].page_number == 1
    assert chunks[-1].page_number == 2
    assert chunks[-1].section_hint == "Second"


def test_chunk_pages_skips_empty_pages() -> None:
    chunks = chunk_pages(
        [
            {"page": 1, "text": "", "section_hint": None},
            {"page": 2, "text": "   \n\n  ", "section_hint": None},
            {"page": 3, "text": "Real content lives here.", "section_hint": None},
        ],
        1,
        1,
    )

    assert len(chunks) == 1
    assert chunks[0].page_number == 3


# --------------------------------------------------- DOCUMENT REPOSITORY


async def test_document_created_and_retrieved(session_factory, owner) -> None:
    document = _make_document(owner.id, "report.pdf", mime_type="application/pdf")

    async with _seeded(session_factory, [document]) as session:
        stored = await DocumentRepository().get_by_id_and_owner(
            session, document.id, owner.id
        )

    assert stored is not None
    assert stored.filename == "report.pdf"
    assert stored.mime_type == "application/pdf"
    assert stored.status == "ready"


async def test_get_by_owner_excludes_deleted(session_factory, owner) -> None:
    live = _make_document(owner.id, "live.txt")
    removed = _make_document(owner.id, "removed.txt")

    async with _seeded(session_factory, [live, removed]) as session:
        repository = DocumentRepository()
        await repository.soft_delete(session, removed)
        await session.commit()

        rows = await repository.get_by_owner(session, owner.id)
        direct = await repository.get_by_id_and_owner(session, removed.id, owner.id)

    assert [row.id for row in rows] == [live.id]
    assert direct is None


async def test_get_by_owner_filters_by_status(session_factory, owner) -> None:
    ready = _make_document(owner.id, "ready.txt", status="ready")
    failed = _make_document(owner.id, "failed.txt", status="failed")

    async with _seeded(session_factory, [ready, failed]) as session:
        rows = await DocumentRepository().get_by_owner(
            session, owner.id, status="failed"
        )

    assert [row.id for row in rows] == [failed.id]


async def test_soft_delete_sets_timestamp_and_status(session_factory, owner) -> None:
    document = _make_document(owner.id, "gone.txt")

    async with _seeded(session_factory, [document]) as session:
        repository = DocumentRepository()
        await repository.soft_delete(session, document)
        await session.commit()

        stored = await repository.get_by_id(session, document.id)

    assert stored.deleted_at is not None
    assert stored.status == "deleted"


async def test_status_transitions(session_factory, owner) -> None:
    document = _make_document(owner.id, "stages.txt", status="uploaded")

    async with _seeded(session_factory, [document]) as session:
        repository = DocumentRepository()

        await repository.mark_processing(session, document)
        assert document.status == "processing"

        await repository.mark_ready(session, document, page_count=3, chunk_count=7)
        assert document.status == "ready"
        assert document.page_count == 3
        assert document.chunk_count == 7

        await repository.mark_failed(session, document, "ValueError: boom")
        assert document.status == "failed"
        assert document.error_message == "ValueError: boom"
        await session.commit()


# ------------------------------------------------------ CHUNK REPOSITORY


async def test_chunks_created_and_retrieved_in_order(session_factory, owner) -> None:
    document = _make_document(owner.id, "ordered.txt")
    chunks = [
        _make_chunk(0, owner.id, "Second chunk text.", chunk_index=1),
        _make_chunk(0, owner.id, "First chunk text.", chunk_index=0),
    ]

    async with session_factory() as session:
        document_repository = DocumentRepository()
        await document_repository.create(session, document)
        chunk_repository = DocumentChunkRepository()
        for chunk in chunks:
            chunk.document_id = document.id
            await chunk_repository.create(session, chunk)
        await session.commit()

        rows = await chunk_repository.get_by_document(session, document.id)

    assert [row.chunk_index for row in rows] == [0, 1]
    assert rows[0].content == "First chunk text."


async def test_search_content_is_case_insensitive(session_factory, owner) -> None:
    document = _make_document(owner.id, "search.txt")

    async with session_factory() as session:
        await DocumentRepository().create(session, document)
        chunk = _make_chunk(document.id, owner.id, "Rahil USES FastAPI every day.")
        await DocumentChunkRepository().create(session, chunk)
        await session.commit()

        rows = await DocumentChunkRepository().search_content(
            session, owner.id, "fastapi"
        )

    assert [row.id for row in rows] == [chunk.id]


async def test_search_content_excludes_pending_chunks(session_factory, owner) -> None:
    document = _make_document(owner.id, "pending.txt")

    async with session_factory() as session:
        await DocumentRepository().create(session, document)
        indexed = _make_chunk(document.id, owner.id, "Indexed FastAPI note.", 0)
        pending = _make_chunk(
            document.id, owner.id, "Pending FastAPI note.", 1, index_status="pending"
        )
        repository = DocumentChunkRepository()
        await repository.create(session, indexed)
        await repository.create(session, pending)
        await session.commit()

        rows = await repository.search_content(session, owner.id, "FastAPI")

    assert [row.id for row in rows] == [indexed.id]


async def test_search_content_excludes_deleted_documents(
    session_factory, owner
) -> None:
    document = _make_document(owner.id, "deleted.txt")

    async with session_factory() as session:
        document_repository = DocumentRepository()
        await document_repository.create(session, document)
        chunk = _make_chunk(document.id, owner.id, "Chunk about Ollama inference.")
        repository = DocumentChunkRepository()
        await repository.create(session, chunk)
        await session.commit()

        await document_repository.soft_delete(session, document)
        await session.commit()

        rows = await repository.search_content(session, owner.id, "Ollama")

    assert rows == []


async def test_delete_by_document_removes_chunks(session_factory, owner) -> None:
    document = _make_document(owner.id, "wipe.txt")

    async with session_factory() as session:
        await DocumentRepository().create(session, document)
        repository = DocumentChunkRepository()
        for index in range(3):
            await repository.create(
                session, _make_chunk(document.id, owner.id, f"Chunk {index}", index)
            )
        await session.commit()

        deleted = await repository.delete_by_document(session, document.id)
        await session.commit()

        remaining = await repository.get_by_document(session, document.id)

    assert deleted == 3
    assert remaining == []


# ------------------------------------------------------------- ROUTES


def test_upload_txt_returns_ready(auth_client, sample_txt_bytes) -> None:
    response = _upload(auth_client, "notes.txt", sample_txt_bytes)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ready"
    assert body["page_count"] == 1
    assert body["chunk_count"] >= 1
    assert body["mime_type"] == "text/plain"
    assert body["file_size"] == len(sample_txt_bytes)


def test_upload_pdf_returns_ready(auth_client, sample_pdf_bytes) -> None:
    response = _upload(
        auth_client, "sample.pdf", sample_pdf_bytes, content_type="application/pdf"
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ready"
    assert body["mime_type"] == "application/pdf"
    assert body["page_count"] >= 1
    assert body["chunk_count"] >= 1


def test_upload_docx_returns_ready(auth_client, sample_docx_bytes) -> None:
    response = _upload(auth_client, "brief.docx", sample_docx_bytes)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "ready"


def test_upload_disallowed_extension_returns_422(auth_client) -> None:
    response = _upload(auth_client, "payload.exe", b"MZ\x90\x00")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert auth_client.get(DOCS_URL).json() == []


def test_upload_without_auth_returns_401(client, owner, sample_txt_bytes) -> None:
    response = client.post(
        f"{DOCS_URL}/upload",
        files={"file": ("notes.txt", sample_txt_bytes, "text/plain")},
    )

    assert response.status_code == 401


def test_unauthenticated_document_routes_return_401(client, owner) -> None:
    responses = [
        client.get(DOCS_URL),
        client.get(f"{DOCS_URL}/1"),
        client.get(f"{DOCS_URL}/1/chunks"),
        client.get(f"{DOCS_URL}/1/pages"),
        client.post(f"{DOCS_URL}/1/retry"),
        client.delete(f"{DOCS_URL}/1"),
        client.post(f"{DOCS_URL}/search", json={"query": "anything"}),
    ]

    assert [response.status_code for response in responses] == [401] * len(responses)


def test_list_and_get_document(auth_client, sample_txt_bytes) -> None:
    created = _upload(
        auth_client, "listed.txt", sample_txt_bytes, display_name="Listed document"
    ).json()

    listed = auth_client.get(DOCS_URL)
    detail = auth_client.get(f"{DOCS_URL}/{created['id']}")

    assert listed.status_code == 200
    assert created["id"] in [row["id"] for row in listed.json()]
    assert detail.status_code == 200
    assert detail.json()["display_name"] == "Listed document"
    assert detail.json()["checksum"]


def test_get_missing_document_returns_404(auth_client) -> None:
    assert auth_client.get(f"{DOCS_URL}/424242").status_code == 404


def test_chunks_endpoint_returns_text(auth_client, sample_txt_bytes) -> None:
    created = _upload(auth_client, "chunks.txt", sample_txt_bytes).json()

    response = auth_client.get(f"{DOCS_URL}/{created['id']}/chunks")

    assert response.status_code == 200
    body = response.json()
    assert len(body) == created["chunk_count"]
    assert "Hello world." in body[0]["content"]
    assert body[0]["index_status"] == "indexed"


def test_pages_endpoint_lists_page_numbers(auth_client, sample_pdf_bytes) -> None:
    created = _upload(auth_client, "pages.pdf", sample_pdf_bytes).json()

    response = auth_client.get(f"{DOCS_URL}/{created['id']}/pages")

    assert response.status_code == 200
    body = response.json()
    assert body[0]["page"] == 1
    assert body[0]["chunk_count"] >= 1


def test_search_endpoint_returns_citations(auth_client, sample_txt_bytes) -> None:
    created = _upload(
        auth_client, "citations.txt", sample_txt_bytes, display_name="Citation source"
    ).json()

    response = auth_client.post(
        f"{DOCS_URL}/search", json={"query": "Hello world", "limit": 3}
    )

    assert response.status_code == 200
    results = response.json()
    assert results
    first = results[0]
    assert first["document_id"] == created["id"]
    assert first["document_name"] == "Citation source"
    assert first["page_number"] == 1
    assert "Hello world." in first["content"]
    assert first["score"] >= 1


def test_search_endpoint_no_match_returns_empty(auth_client, sample_txt_bytes) -> None:
    _upload(auth_client, "quiet.txt", sample_txt_bytes)

    response = auth_client.post(
        f"{DOCS_URL}/search", json={"query": "zebra xylophone"}
    )

    assert response.status_code == 200
    assert response.json() == []


def test_delete_document_removes_row_chunks_and_file(
    auth_client, sample_txt_bytes, session_factory
) -> None:
    created = _upload(auth_client, "removable.txt", sample_txt_bytes).json()

    response = auth_client.delete(f"{DOCS_URL}/{created['id']}")

    assert response.status_code == 200
    # M9.5: delete is permanent, so the response says so.
    assert response.json() == {"deleted": True, "permanent": True}
    assert auth_client.get(f"{DOCS_URL}/{created['id']}").status_code == 404
    assert created["id"] not in [
        row["id"] for row in auth_client.get(DOCS_URL).json()
    ]

    async def _chunk_count() -> int:
        async with session_factory() as session:
            return await DocumentChunkRepository().count(session)

    assert asyncio.run(_chunk_count()) == 0


def test_delete_missing_document_returns_404(auth_client) -> None:
    assert auth_client.delete(f"{DOCS_URL}/424242").status_code == 404


def test_retry_on_ready_document_returns_400(auth_client, sample_txt_bytes) -> None:
    created = _upload(auth_client, "retry.txt", sample_txt_bytes).json()

    response = auth_client.post(f"{DOCS_URL}/{created['id']}/retry")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_document_state"


def test_retry_missing_document_returns_404(auth_client) -> None:
    assert auth_client.post(f"{DOCS_URL}/424242/retry").status_code == 404


def test_upload_failed_extraction_marks_failed(
    auth_client, monkeypatch
) -> None:
    from app.services.documents import processor as processor_module

    monkeypatch.setattr(processor_module, "MIN_EXTRACTED_CHARS", 10_000)

    response = _upload(auth_client, "empty.txt", b"too short")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed"
    assert body["chunk_count"] == 0

    detail = auth_client.get(f"{DOCS_URL}/{body['id']}").json()
    assert "No text could be extracted" in detail["error_message"]


# -------------------------------------------------- PIPELINE INTEGRATION


def test_pipeline_chunks_uploaded_text(auth_client, session_factory) -> None:
    content = "\n\n".join(
        [f"Paragraph {index} about R Matrix and local inference." for index in range(30)]
    ).encode("utf-8")

    created = _upload(auth_client, "long.txt", content).json()

    assert created["status"] == "ready"
    assert created["chunk_count"] > 1

    chunks = auth_client.get(f"{DOCS_URL}/{created['id']}/chunks").json()
    assert len(chunks) == created["chunk_count"]
    assert chunks[0]["content"].startswith("Paragraph 0")
    assert all(chunk["index_status"] == "indexed" for chunk in chunks)


def test_pipeline_audit_event_written(
    auth_client, session_factory, sample_txt_bytes
) -> None:
    from app.models import AuditEvent

    created = _upload(auth_client, "audited.txt", sample_txt_bytes).json()

    async def _audit() -> list[str]:
        async with session_factory() as session:
            result = await session.execute(
                select(AuditEvent).where(AuditEvent.action == "document_processed")
            )
            return [row.detail for row in result.scalars().all()]

    details = asyncio.run(_audit())
    assert any(detail and detail.startswith("chunks=") for detail in details)
    assert created["status"] == "ready"


# ------------------------------------------------------------- RETRIEVAL


async def test_search_documents_returns_named_citations(
    session_factory, owner
) -> None:
    document = _make_document(
        owner.id, "vault.txt", display_name="Vault notes", status="ready"
    )

    async with session_factory() as session:
        await DocumentRepository().create(session, document)
        chunk = _make_chunk(
            document.id, owner.id, "R Matrix uses Ollama for inference.", 0
        )
        await DocumentChunkRepository().create(session, chunk)
        await session.commit()

        results = await search_documents(owner.id, "Which model does Ollama run?", session)

    assert results
    assert results[0]["document_name"] == "Vault notes"
    assert results[0]["chunk_id"] == chunk.id
    assert results[0]["page_number"] == 1
    # M9.5 added from_ocr and match_type; the rest of the shape is unchanged.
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


async def test_search_documents_no_match_returns_empty(session_factory, owner) -> None:
    document = _make_document(owner.id, "quiet.txt")

    async with session_factory() as session:
        await DocumentRepository().create(session, document)
        await DocumentChunkRepository().create(
            session, _make_chunk(document.id, owner.id, "Nothing relevant here.", 0)
        )
        await session.commit()

        results = await search_documents(owner.id, "zebra xylophone", session)

    assert results == []


async def test_build_document_context_formats_excerpts(
    session_factory, owner
) -> None:
    document = _make_document(owner.id, "ctx.txt", display_name="Context doc")

    async with session_factory() as session:
        await DocumentRepository().create(session, document)
        await DocumentChunkRepository().create(
            session, _make_chunk(document.id, owner.id, "FastAPI serves the API.", 0)
        )
        await session.commit()

        context = await build_document_context(owner.id, "Where is FastAPI used?", session)

    assert context.startswith("Relevant document excerpts:")
    assert "[Context doc, page 1]" in context
    assert "FastAPI serves the API." in context


async def test_build_document_context_empty_without_matches(
    session_factory, owner
) -> None:
    async with session_factory() as session:
        context = await build_document_context(owner.id, "anything at all", session)

    assert context == ""
