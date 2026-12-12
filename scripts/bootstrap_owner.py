"""Create the single owner account from environment variables.

Never prints the password. Safe to re-run: exits 0 if an owner already exists.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"

# Accept either layout: a .env at the repo root or backend/.env.
# override=False keeps a value the caller exported: an explicit DATABASE_URL on
# the command line must win over the one written in the file.
load_dotenv(REPO_ROOT / ".env", override=False)
load_dotenv(BACKEND_DIR / ".env", override=False)

# Import the app package and resolve the relative SQLite path from backend/.
sys.path.insert(0, str(BACKEND_DIR))
os.chdir(BACKEND_DIR)

from sqlalchemy.exc import SQLAlchemyError  # noqa: E402

from app.core.errors import ConflictError, ValidationError  # noqa: E402
from app.db.engine import async_session_factory  # noqa: E402
from app.services.auth.bootstrap import bootstrap_owner  # noqa: E402

REQUIRED_ENV = ("OWNER_DISPLAY_NAME", "OWNER_USERNAME", "OWNER_PASSWORD")


async def main() -> int:
    missing = [name for name in REQUIRED_ENV if not os.getenv(name)]
    if missing:
        print(f"Missing required environment variables: {', '.join(missing)}")
        return 1

    async with async_session_factory() as session:
        try:
            profile = await bootstrap_owner(
                session,
                display_name=os.environ["OWNER_DISPLAY_NAME"],
                username=os.environ["OWNER_USERNAME"],
                password=os.environ["OWNER_PASSWORD"],
                telegram_chat_id=os.getenv("TELEGRAM_OWNER_CHAT_ID", ""),
            )
        except ConflictError:
            print("Owner already exists. Nothing changed.")
            return 0
        except ValidationError as exc:
            print(exc.message)
            return 1
        except SQLAlchemyError as exc:
            # Table missing or database unreachable; no credentials are printed.
            print(f"Database error: {exc.__class__.__name__}")
            return 1

    print(f"Owner account created. ID: {profile.id}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
