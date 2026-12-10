#!/usr/bin/env python
"""Keep only the newest N backup folders under backups/.

Usage (from the repo root):

    python scripts/prune_backups.py --keep 5          # dry run, deletes nothing
    python scripts/prune_backups.py --keep 5 --yes    # deletes the old ones

Backups are named YYYY-MM-DD_HHMMSS, so name order is age order. Without
--yes the script only prints what it would remove.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BACKUPS_DIR = REPO_ROOT / "backups"
DEFAULT_KEEP = 5


def _human_size(size: int) -> str:
    units = ["B", "KB", "MB", "GB"]
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def _directory_bytes(path: Path) -> int:
    total = 0
    for entry in path.rglob("*"):
        if entry.is_file():
            try:
                total += entry.stat().st_size
            except OSError:
                continue
    return total


def backup_folders(backups_dir: Path) -> list[Path]:
    """Backup folders, newest first."""
    if not backups_dir.is_dir():
        return []
    folders = [entry for entry in backups_dir.iterdir() if entry.is_dir()]
    return sorted(folders, key=lambda entry: entry.name, reverse=True)


def plan(backups_dir: Path, keep: int) -> tuple[list[Path], list[Path]]:
    """(folders to keep, folders to remove)."""
    folders = backup_folders(backups_dir)
    kept_count = max(1, keep)
    return folders[:kept_count], folders[kept_count:]


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prune old R Matrix backups.")
    parser.add_argument(
        "--keep",
        type=int,
        default=DEFAULT_KEEP,
        help=f"how many of the newest backups to keep (default {DEFAULT_KEEP})",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="actually delete; without this the script only reports",
    )
    parser.add_argument(
        "--dir",
        default=str(DEFAULT_BACKUPS_DIR),
        help="backups folder (default: backups/ in the repo)",
    )
    args = parser.parse_args(argv)

    if args.keep < 1:
        print("ERROR: --keep must be 1 or more.")
        return 1

    backups_dir = Path(args.dir).expanduser()
    if not backups_dir.is_dir():
        print(f"No backups folder at {backups_dir}. Nothing to do.")
        return 0

    keep, remove = plan(backups_dir, args.keep)
    print(f"Backups folder : {backups_dir}")
    print(f"Keeping newest : {len(keep)}")

    if not remove:
        print("Nothing to prune.")
        return 0

    freed = 0
    for folder in remove:
        size = _directory_bytes(folder)
        if args.yes:
            try:
                shutil.rmtree(folder)
            except OSError as exc:
                print(f"  could not remove {folder.name}: {exc.__class__.__name__}")
                continue
            print(f"  removed {folder.name} ({_human_size(size)})")
            freed += size
        else:
            print(f"  would remove {folder.name} ({_human_size(size)})")
            freed += size

    if args.yes:
        print(f"Pruned {len(remove)} backup(s), {_human_size(freed)} freed.")
    else:
        print(
            f"DRY RUN: {len(remove)} backup(s), {_human_size(freed)} would be freed. "
            "Add --yes to delete."
        )
    return 0


def main() -> int:
    try:
        return run()
    except Exception as exc:  # noqa: BLE001 - CLI must report, not traceback
        print(f"ERROR: prune failed: {exc.__class__.__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
