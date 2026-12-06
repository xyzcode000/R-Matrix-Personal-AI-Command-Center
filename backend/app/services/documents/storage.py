from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path

import aiofiles

from app.core.config import get_settings
from app.core.errors import ValidationError

logger = logging.getLogger("r_matrix.documents.storage")

settings = get_settings()

ALLOWED_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".doc",
    ".txt",
    ".md",
    ".csv",
    ".xlsx",
    ".xls",
    ".pptx",
    ".ppt",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".tiff",
}

MAX_FILE_SIZE_BYTES = settings.max_file_size_mb * 1024 * 1024

# Everything outside this class is replaced, so no separator, drive letter or
# traversal sequence can survive into a path component.
_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9._-]")
MAX_SAFE_NAME_LENGTH = 100


def _safe_name(original_filename: str) -> str:
    # Path(...).name drops any directory part a client tried to send first.
    base = Path(str(original_filename or "").replace("\\", "/")).name
    safe = _UNSAFE_CHARS.sub("_", base)[:MAX_SAFE_NAME_LENGTH]
    # A name of only dots would still be a relative path component.
    if not safe or set(safe) == {"."}:
        safe = "file"
    return safe


def _storage_root() -> Path:
    return Path(settings.file_storage_root)


def get_storage_path(
    owner_id: int,
    document_id: int,
    original_filename: str,
) -> Path:
    """``FILE_STORAGE_ROOT/owner_{id}/{document_id}_{safe_name}``."""
    return _storage_root() / f"owner_{owner_id}" / f"{document_id}_{_safe_name(original_filename)}"


def compute_checksum(content: bytes) -> str:
    """SHA-256 hex digest of content."""
    return hashlib.sha256(content).hexdigest()


async def save_upload(
    owner_id: int,
    document_id: int,
    filename: str,
    content: bytes,
) -> tuple[Path, str]:
    """Validate and write an upload. Returns its path and checksum.

    Raises ValidationError for a disallowed type or an oversized file; nothing
    is written in that case.
    """
    suffix = Path(str(filename or "")).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise ValidationError("File type not allowed.")

    size = len(content)
    if size > MAX_FILE_SIZE_BYTES:
        raise ValidationError(
            f"File exceeds {settings.max_file_size_mb}MB limit."
        )

    checksum = compute_checksum(content)
    storage_path = get_storage_path(owner_id, document_id, filename)

    storage_path.parent.mkdir(parents=True, exist_ok=True)
    async with aiofiles.open(storage_path, "wb") as handle:
        await handle.write(content)

    # Content is never logged; only the name, size and a checksum prefix.
    logger.info(
        "Stored upload: filename=%s size=%s checksum=%s",
        storage_path.name,
        size,
        checksum[:8],
    )
    return storage_path, checksum


async def delete_file(storage_path: str) -> bool:
    """Delete a stored file. Returns False when it was already gone."""
    if not storage_path:
        return False
    path = Path(storage_path)
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError as exc:  # noqa: BLE001 - cleanup must never raise
        logger.warning(
            "Document file could not be deleted: name=%s error=%s",
            path.name,
            type(exc).__name__,
        )
        return False
