#!/usr/bin/env python
"""Create a timestamped backup of the R Matrix database and file storage.

Usage (from the repo root):

    python scripts/backup.py

Output goes to backups/YYYY-MM-DD_HHMMSS/. Nothing is written outside the
repository, and the SQLite dump is taken with iterdump() so the database is
never copied mid-transaction.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
ENV_FILE = BACKEND_DIR / ".env"


def _resolve_backend_path(value: str) -> Path:
    """Resolve a configured path relative to backend/ (where .env lives)."""
    path = Path(value).expanduser()
    return path if path.is_absolute() else (BACKEND_DIR / path).resolve()


def _sqlite_path_from_url(database_url: str) -> Path:
    _, separator, rest = database_url.partition(":///")
    if not separator or not rest or rest == ":memory:":
        raise ValueError(f"Cannot derive a file path from DATABASE_URL: {database_url}")
    return _resolve_backend_path(rest)


def _human_size(size: int) -> str:
    units = ["B", "KB", "MB", "GB"]
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def _dump_sqlite(source: Path, destination: Path) -> None:
    """Copy a live SQLite database using its logical dump."""
    reader = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        writer = sqlite3.connect(destination)
        try:
            with writer:
                for statement in reader.iterdump():
                    writer.execute(statement)
        finally:
            writer.close()
    finally:
        reader.close()


def run_backup() -> int:
    load_dotenv(ENV_FILE)
    database_url = os.getenv("DATABASE_URL", "sqlite:///./data/r_matrix.db")
    file_storage_value = os.getenv("FILE_STORAGE_ROOT", "./data/file_storage")

    if not database_url.startswith("sqlite"):
        print(f"ERROR: only SQLite backups are supported, got: {database_url.split('://')[0]}")
        return 1

    db_path = _sqlite_path_from_url(database_url)
    if not db_path.is_file():
        print(f"ERROR: database file not found: {db_path}")
        return 1

    storage_path = _resolve_backend_path(file_storage_value)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    destination = REPO_ROOT / "backups" / timestamp
    destination.mkdir(parents=True, exist_ok=True)

    print("R Matrix backup")
    print(f"  database source : {db_path}")
    print(f"  backup folder   : {destination}")

    db_backup = destination / db_path.name
    _dump_sqlite(db_path, db_backup)
    print(f"  database        : {db_path.name} ({_human_size(db_backup.stat().st_size)})")

    if storage_path.is_dir():
        storage_backup = destination / "file_storage"
        shutil.copytree(storage_path, storage_backup)
        files = [p for p in storage_backup.rglob("*") if p.is_file()]
        total = sum(p.stat().st_size for p in files)
        print(f"  file_storage    : {len(files)} files ({_human_size(total)})")
    else:
        print(f"  file_storage    : skipped (no directory at {storage_path})")

    print(f"Backup complete: {destination}")
    return 0


def main() -> int:
    try:
        return run_backup()
    except Exception as exc:  # noqa: BLE001 - CLI must report, not traceback
        print(f"ERROR: backup failed: {exc.__class__.__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
