#!/usr/bin/env python
"""Reclaim free space in the R Matrix SQLite file.

Usage (from the repo root):

    python scripts/compact_db.py

Stop the backend first: VACUUM needs the database to itself. The script
checkpoints the WAL, runs VACUUM in autocommit mode and prints the size before
and after. It reads DATABASE_URL from backend/.env, like scripts/backup.py.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
ENV_FILE = BACKEND_DIR / ".env"

SIDECAR_SUFFIXES = ("-wal", "-shm")
VACUUM_TIMEOUT_SECONDS = 60.0


def _resolve_backend_path(value: str) -> Path:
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


def _database_bytes(path: Path) -> int:
    total = 0
    for candidate in (path, *[Path(f"{path}{suffix}") for suffix in SIDECAR_SUFFIXES]):
        try:
            total += candidate.stat().st_size
        except OSError:
            continue
    return total


def compact(path: Path) -> tuple[int, int]:
    """Checkpoint, VACUUM and return the size before and after."""
    before = _database_bytes(path)
    connection = sqlite3.connect(
        str(path), isolation_level=None, timeout=VACUUM_TIMEOUT_SECONDS
    )
    try:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        connection.execute("VACUUM")
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        connection.close()
    return before, _database_bytes(path)


def run() -> int:
    load_dotenv(ENV_FILE)
    database_url = os.getenv("DATABASE_URL", "sqlite:///./data/r_matrix.db")

    if not database_url.startswith("sqlite"):
        print(f"ERROR: only SQLite is supported, got: {database_url.split('://')[0]}")
        return 1

    db_path = _sqlite_path_from_url(database_url)
    if not db_path.is_file():
        print(f"ERROR: database file not found: {db_path}")
        return 1

    print("R Matrix compact")
    print(f"  database : {db_path}")

    try:
        before, after = compact(db_path)
    except sqlite3.DatabaseError as exc:
        print(
            "ERROR: VACUUM failed. Stop the backend and try again "
            f"({exc.__class__.__name__}: {exc})."
        )
        return 1

    print(f"  before   : {_human_size(before)}")
    print(f"  after    : {_human_size(after)}")
    print(f"  reclaimed: {_human_size(max(0, before - after))}")
    return 0


def main() -> int:
    try:
        return run()
    except Exception as exc:  # noqa: BLE001 - CLI must report, not traceback
        print(f"ERROR: compact failed: {exc.__class__.__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
