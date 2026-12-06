#!/usr/bin/env python
"""Restore the R Matrix database and file storage from a backup folder.

Usage (from the repo root):

    python scripts/restore.py backups/2026-12-06_131500

The script validates the backup, asks for explicit confirmation and only then
overwrites the live database and file storage.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
ENV_FILE = BACKEND_DIR / ".env"

CONFIRMATION = "yes"


def _resolve_backend_path(value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (BACKEND_DIR / path).resolve()


def _sqlite_path_from_url(database_url: str) -> Path:
    _, separator, rest = database_url.partition(":///")
    if not separator or not rest or rest == ":memory:":
        raise ValueError(f"Cannot derive a file path from DATABASE_URL: {database_url}")
    return _resolve_backend_path(rest)


def _validate_backup(backup_dir: Path) -> tuple[Path, Path | None]:
    if not backup_dir.exists():
        raise FileNotFoundError(f"Backup folder not found: {backup_dir}")
    if not backup_dir.is_dir():
        raise NotADirectoryError(f"Backup path is not a folder: {backup_dir}")

    candidates = sorted(backup_dir.glob("*.db")) + sorted(backup_dir.glob("*.sqlite3"))
    if not candidates:
        raise FileNotFoundError(
            f"No .db or .sqlite3 file found in backup folder: {backup_dir}"
        )
    db_file = candidates[0]

    # A backup must be a readable SQLite database, not a truncated dump.
    probe = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)
    try:
        probe.execute("SELECT count(*) FROM sqlite_master").fetchone()
    finally:
        probe.close()

    storage_dir = backup_dir / "file_storage"
    return db_file, storage_dir if storage_dir.is_dir() else None


def _restore_sqlite(source: Path, target: Path) -> None:
    """Rebuild the target database from the backup dump, then swap it in."""
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_name(target.name + ".restoring")
    staging.unlink(missing_ok=True)

    reader = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        writer = sqlite3.connect(staging)
        try:
            with writer:
                for statement in reader.iterdump():
                    writer.execute(statement)
        finally:
            writer.close()
    finally:
        reader.close()

    # Stale write-ahead files would contradict the restored database.
    for suffix in ("-wal", "-shm"):
        Path(str(target) + suffix).unlink(missing_ok=True)
    staging.replace(target)


def run_restore(backup_arg: str) -> int:
    load_dotenv(ENV_FILE)
    database_url = os.getenv("DATABASE_URL", "sqlite:///./data/r_matrix.db")
    file_storage_value = os.getenv("FILE_STORAGE_ROOT", "./data/file_storage")

    if not database_url.startswith("sqlite"):
        print(f"ERROR: only SQLite restores are supported, got: {database_url.split('://')[0]}")
        return 1

    backup_dir = Path(backup_arg).expanduser()
    if not backup_dir.is_absolute():
        backup_dir = (Path.cwd() / backup_dir).resolve()

    db_source, storage_source = _validate_backup(backup_dir)
    db_target = _sqlite_path_from_url(database_url)
    storage_target = _resolve_backend_path(file_storage_value)

    print("R Matrix restore")
    print(f"  backup folder : {backup_dir}")
    print(f"  database      : {db_source.name} -> {db_target}")
    if storage_source is not None:
        print(f"  file_storage  : {storage_source} -> {storage_target}")
    else:
        print("  file_storage  : not present in this backup, will be left untouched")
    print()
    print("This OVERWRITES the live database and file storage. Stop the server first.")
    print(f'Type "{CONFIRMATION}" to continue: ', end="", flush=True)

    answer = sys.stdin.readline().strip().lower()
    if answer != CONFIRMATION:
        print("Restore cancelled. Nothing was changed.")
        return 1

    _restore_sqlite(db_source, db_target)
    print(f"Restored database from {db_source}")

    if storage_source is not None:
        shutil.copytree(storage_source, storage_target, dirs_exist_ok=True)
        files = [p for p in storage_target.rglob("*") if p.is_file()]
        print(f"Restored file_storage ({len(files)} files) from {storage_source}")

    print(f"Restore complete from {backup_dir}")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("Usage: python scripts/restore.py <backup-folder>")
        return 1
    try:
        return run_restore(argv[1])
    except Exception as exc:  # noqa: BLE001 - CLI must report, not traceback
        print(f"ERROR: restore failed: {exc.__class__.__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
