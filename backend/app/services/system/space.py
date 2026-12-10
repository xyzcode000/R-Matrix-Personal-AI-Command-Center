"""Disk use and space reclaim for the local database and file storage.

Permanent deletes free rows and vectors, but SQLite keeps the freed pages in
the file until a VACUUM runs. These helpers report what is on disk and run that
VACUUM on a dedicated connection, outside any SQLAlchemy transaction.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ValidationError
from app.models.documents import ChunkEmbedding, Document, DocumentChunk

logger = logging.getLogger("r_matrix.system.space")

settings = get_settings()

# SQLite keeps these beside the database file while in WAL mode.
SIDECAR_SUFFIXES = ("-wal", "-shm")
VACUUM_TIMEOUT_SECONDS = 60.0
# backend/app/services/system/space.py -> repository root
REPO_ROOT = Path(__file__).resolve().parents[4]


def database_file() -> Path | None:
    """The SQLite file behind DATABASE_URL, or None for other databases."""
    url = settings.database_url
    if not url.startswith("sqlite"):
        return None
    _, separator, rest = url.partition(":///")
    if not separator or not rest or rest == ":memory:" or rest.startswith("file:"):
        return None
    return Path(rest).expanduser()


def backups_directory() -> Path:
    return REPO_ROOT / "backups"


def path_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def database_bytes(path: Path) -> int:
    """The database file plus its WAL and shared-memory sidecars."""
    return path_size(path) + sum(
        path_size(Path(f"{path}{suffix}")) for suffix in SIDECAR_SUFFIXES
    )


def directory_bytes(path: Path) -> int:
    """Total size of every file below a directory; 0 when it does not exist."""
    if not path.is_dir():
        return 0
    total = 0
    for entry in path.rglob("*"):
        if entry.is_file():
            total += path_size(entry)
    return total


async def storage_report(db_session: AsyncSession) -> dict:
    """Sizes on disk plus live row counts."""
    path = database_file()

    documents = await db_session.execute(
        select(func.count(Document.id)).where(Document.deleted_at.is_(None))
    )
    chunks = await db_session.execute(select(func.count(DocumentChunk.id)))
    vectors = await db_session.execute(select(func.count(ChunkEmbedding.id)))

    db_size = database_bytes(path) if path is not None else 0
    storage_size = directory_bytes(Path(settings.file_storage_root))
    backups_size = directory_bytes(backups_directory())

    return {
        "db_path": str(path) if path is not None else None,
        "db_size_bytes": db_size,
        "file_storage_bytes": storage_size,
        "backups_bytes": backups_size,
        "document_count": int(documents.scalar_one() or 0),
        "chunk_count": int(chunks.scalar_one() or 0),
        "vector_count": int(vectors.scalar_one() or 0),
        "total_bytes": db_size + storage_size + backups_size,
    }


def _vacuum(path: Path) -> tuple[int, int]:
    """Checkpoint the WAL, VACUUM, and report the size before and after.

    ``isolation_level=None`` puts sqlite3 in autocommit mode: VACUUM refuses to
    run inside a transaction, which is why this cannot use the app's session.
    """
    before = database_bytes(path)
    connection = sqlite3.connect(
        str(path), isolation_level=None, timeout=VACUUM_TIMEOUT_SECONDS
    )
    try:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        connection.execute("VACUUM")
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        connection.close()
    return before, database_bytes(path)


async def compact_database() -> dict:
    """Reclaim free pages in the database file and report the change."""
    path = database_file()
    if path is None:
        raise ValidationError("Storage compaction needs a SQLite database.")
    if not path.is_file():
        raise ValidationError("The database file was not found.")

    before, after = await asyncio.to_thread(_vacuum, path)
    logger.info(
        "Database compacted: bytes_before=%s bytes_after=%s", before, after
    )
    return {
        "db_path": str(path),
        "bytes_before": before,
        "bytes_after": after,
        "reclaimed_bytes": max(0, before - after),
    }
