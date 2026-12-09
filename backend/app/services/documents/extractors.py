from __future__ import annotations

import logging
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

import openpyxl
from docx import Document as load_docx
from pptx import Presentation

try:  # PyMuPDF >= 1.24 exposes the modern module name
    import pymupdf as fitz
except ImportError:  # pragma: no cover - older installs only
    import fitz

logger = logging.getLogger("r_matrix.documents.extractors")

# Below this many characters a PDF page is treated as scanned and OCR'd.
MIN_DIGITAL_TEXT_CHARS = 20
OCR_TIMEOUT_SECONDS = 120
OCR_LANGUAGE = "eng"
SECTION_HINT_MAX_CHARS = 80

# Tesseract's Windows installer does not add itself to PATH, so look where it
# actually installs before giving up.
TESSERACT_CANDIDATES = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
)

_MULTIPLE_SPACES = re.compile(r"[ \t]{2,}")
_TRAILING_SPACES = re.compile(r"[ \t]+\n")
_MANY_BLANK_LINES = re.compile(r"\n{3,}")


@lru_cache(maxsize=1)
def find_tesseract() -> str | None:
    """Absolute path to the Tesseract binary, or None when it is absent."""
    on_path = shutil.which("tesseract")
    if on_path:
        return on_path
    for candidate in TESSERACT_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


def tesseract_available() -> bool:
    return find_tesseract() is not None


def _clean_text(text: str) -> str:
    """Normalise line endings and collapse whitespace, keeping paragraphs."""
    normalised = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    normalised = _TRAILING_SPACES.sub("\n", normalised)
    normalised = _MULTIPLE_SPACES.sub(" ", normalised)
    normalised = _MANY_BLANK_LINES.sub("\n\n", normalised)
    return normalised.strip()


def _run_ocr(image_path: Path) -> str:
    """OCR an image file through the Tesseract CLI."""
    binary = find_tesseract()
    if binary is None:
        logger.warning("OCR skipped: Tesseract is not installed or on PATH.")
        return ""

    try:
        result = subprocess.run(  # noqa: S603 - fixed binary, no shell
            [binary, str(image_path), "stdout", "-l", OCR_LANGUAGE],
            capture_output=True,
            text=True,
            timeout=OCR_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # noqa: BLE001 - extraction must never raise
        logger.warning("OCR failed: %s", type(exc).__name__)
        return ""

    if result.returncode != 0:
        logger.warning("OCR returned exit code %s", result.returncode)
        return ""
    return result.stdout or ""


def _ocr_pdf_page(page, page_number: int) -> str:
    """Render one PDF page to PNG in a temp file and OCR it."""
    if find_tesseract() is None:
        logger.warning(
            "OCR skipped for PDF page %s: Tesseract unavailable.", page_number
        )
        return ""

    temp_path: Path | None = None
    try:
        pixmap = page.get_pixmap(dpi=200)
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
            temp_path = Path(handle.name)
        pixmap.save(str(temp_path))
        return _clean_text(_run_ocr(temp_path))
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "PDF OCR failed on page %s: %s", page_number, type(exc).__name__
        )
        return ""
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass


def extract_pdf(file_path: Path) -> list[dict]:
    """Digital text per page, falling back to OCR for scanned pages."""
    pages: list[dict] = []
    document = None
    try:
        document = fitz.open(str(file_path))
        for page_number, page in enumerate(document, start=1):
            text = ""
            try:
                text = _clean_text(page.get_text("text") or "")
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "PDF text extraction failed on page %s: %s",
                    page_number,
                    type(exc).__name__,
                )

            used_ocr = False
            if len(text) < MIN_DIGITAL_TEXT_CHARS:
                ocr_text = _ocr_pdf_page(page, page_number)
                if len(ocr_text) > len(text):
                    text = ocr_text
                    used_ocr = True

            pages.append(
                {
                    "page": page_number,
                    "text": text,
                    "section_hint": None,
                    "ocr": used_ocr,
                }
            )
    except Exception as exc:  # noqa: BLE001 - return whatever was extracted
        logger.warning("PDF extraction failed: %s", type(exc).__name__)
    finally:
        if document is not None:
            try:
                document.close()
            except Exception:  # noqa: BLE001
                pass
    return pages


def extract_docx(file_path: Path) -> list[dict]:
    """All paragraphs of a DOCX as a single page."""
    try:
        document = load_docx(str(file_path))
        paragraphs = [paragraph.text for paragraph in document.paragraphs]

        heading: str | None = None
        for paragraph in document.paragraphs:
            style = (paragraph.style.name or "").lower() if paragraph.style else ""
            if style.startswith("heading") and paragraph.text.strip():
                heading = paragraph.text.strip()[:SECTION_HINT_MAX_CHARS]
                break

        text = _clean_text("\n".join(paragraphs))
        return [{"page": 1, "text": text, "section_hint": heading, "ocr": False}]
    except Exception as exc:  # noqa: BLE001
        logger.warning("DOCX extraction failed: %s", type(exc).__name__)
        return []


def extract_xlsx(file_path: Path) -> list[dict]:
    """One page per non-empty worksheet, cells tab-separated."""
    pages: list[dict] = []
    try:
        workbook = openpyxl.load_workbook(
            str(file_path), read_only=True, data_only=True
        )
        try:
            for page_number, sheet in enumerate(workbook.worksheets, start=1):
                lines = []
                for row in sheet.iter_rows(values_only=True):
                    values = ["" if cell is None else str(cell) for cell in row]
                    if any(value.strip() for value in values):
                        lines.append("\t".join(values).rstrip())
                text = _clean_text("\n".join(lines))
                if not text:
                    continue
                pages.append(
                    {
                        "page": page_number,
                        "text": text,
                        "section_hint": (sheet.title or "")[:200] or None,
                        "ocr": False,
                    }
                )
        finally:
            workbook.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("XLSX extraction failed: %s", type(exc).__name__)
    return pages


def extract_pptx(file_path: Path) -> list[dict]:
    """One page per slide, with the first text shape as the section hint."""
    pages: list[dict] = []
    try:
        presentation = Presentation(str(file_path))
        for page_number, slide in enumerate(presentation.slides, start=1):
            texts = []
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    content = shape.text_frame.text
                    if content.strip():
                        texts.append(content)
            text = _clean_text("\n".join(texts))
            pages.append(
                {
                    "page": page_number,
                    "text": text,
                    "section_hint": (
                        texts[0].strip().splitlines()[0][:SECTION_HINT_MAX_CHARS]
                        if texts
                        else None
                    ),
                    "ocr": False,
                }
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("PPTX extraction failed: %s", type(exc).__name__)
    return pages


def extract_text(file_path: Path) -> list[dict]:
    """Plain text, markdown or CSV as a single page."""
    try:
        raw = Path(file_path).read_bytes()
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError:
            decoded = raw.decode("latin-1", errors="replace")
        return [
            {"page": 1, "text": _clean_text(decoded), "section_hint": None, "ocr": False}
        ]
    except Exception as exc:  # noqa: BLE001
        logger.warning("Text extraction failed: %s", type(exc).__name__)
        return []


def extract_image(file_path: Path) -> list[dict]:
    """OCR a standalone image; empty text when Tesseract is unavailable."""
    if find_tesseract() is None:
        logger.warning("Image OCR skipped: Tesseract is not installed or on PATH.")
        return [{"page": 1, "text": "", "section_hint": None, "ocr": True}]

    try:
        # An image has no text layer, so whatever comes out is OCR output.
        return [
            {
                "page": 1,
                "text": _clean_text(_run_ocr(Path(file_path))),
                "section_hint": None,
                "ocr": True,
            }
        ]
    except Exception as exc:  # noqa: BLE001
        logger.warning("Image extraction failed: %s", type(exc).__name__)
        return [{"page": 1, "text": "", "section_hint": None, "ocr": True}]


MIME_TO_EXTRACTOR: dict[str, Callable[[Path], list[dict]]] = {
    "application/pdf": extract_pdf,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": (
        extract_docx
    ),
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": (
        extract_xlsx
    ),
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": (
        extract_pptx
    ),
    "text/plain": extract_text,
    "text/markdown": extract_text,
    "text/csv": extract_text,
    "image/png": extract_image,
    "image/jpeg": extract_image,
    "image/gif": extract_image,
    "image/webp": extract_image,
    "image/tiff": extract_image,
}


def get_extractor(
    mime_type: str, file_path: Path
) -> Callable[[Path], list[dict]] | None:
    """Pick an extractor for a MIME type; unknown text/* still gets read."""
    normalised = (mime_type or "").split(";", 1)[0].strip().lower()
    extractor = MIME_TO_EXTRACTOR.get(normalised)
    if extractor is not None:
        return extractor
    if normalised.startswith("text/"):
        return extract_text
    return None
