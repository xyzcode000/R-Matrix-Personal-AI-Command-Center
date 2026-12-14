"""Write ``backend/openapi.json`` from the app object, without a server.

The frontend generates its TypeScript types from this file, so it must be a
plain function of the code: same input, same bytes. No server, no database
connection and no network call happens here — ``app.openapi()`` only walks the
registered routes.

Usage, from the repository root:

    python scripts/export_openapi.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
TARGET = BACKEND_DIR / "openapi.json"


def build_spec() -> dict:
    """Import the app the way a server would, then return its schema."""
    # ``Settings`` reads .env relative to the working directory, and the package
    # is imported as ``app`` from backend/, so both have to be set up here.
    sys.path.insert(0, str(BACKEND_DIR))
    os.chdir(BACKEND_DIR)

    from app.main import app  # noqa: PLC0415 - import after the path is ready

    return app.openapi()


def main() -> int:
    spec = build_spec()
    # sort_keys + a fixed indent + one trailing newline: a diff then shows only
    # a real API change, never a reordering of keys.
    text = json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    TARGET.write_text(text, encoding="utf-8", newline="\n")
    paths = spec.get("paths", {})
    operations = sum(
        1
        for item in paths.values()
        for method in item
        if method in {"get", "post", "put", "patch", "delete"}
    )
    print(f"Wrote backend/openapi.json: {len(text)} bytes, {len(paths)} paths, {operations} operations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
