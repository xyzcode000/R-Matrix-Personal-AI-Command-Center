"""Dev-only auto-session gate (temporary: delete when the login screen ships).

The frontend has no login screen yet, so it needs one honest way to obtain a
real session. This module holds the three conditions that make that possible and
the check that refuses to start the app when they do not all hold.

Nothing here touches ``require_auth`` or the real login flow: the route it
guards is a separate dev-only path that creates a normal session row.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("r_matrix.dev_session")

# Hosts that are this computer only. A session without a password must never be
# reachable from the network.
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

# The dev session lasts 12 hours. Long enough for a day of frontend work, short
# enough that a forgotten session dies on its own.
DEV_SESSION_EXPIRY_SECONDS = 12 * 60 * 60

ENV_VAR = "DEV_AUTO_SESSION"


def dev_auto_session_is_enabled(settings) -> bool:
    """True only when the flag is on *and* both safety conditions hold."""
    return (
        bool(getattr(settings, "dev_auto_session", False))
        and str(getattr(settings, "app_env", "")).strip().lower() == "development"
        and str(getattr(settings, "app_host", "")).strip().lower() in LOOPBACK_HOSTS
    )


def ensure_dev_auto_session_settings(settings) -> None:
    """Refuse to start when the flag is on but the environment is not safe.

    Called while ``app.main`` is imported, so a bad combination stops the server
    before it can serve a single request. The flag off is always allowed.
    """
    if not bool(getattr(settings, "dev_auto_session", False)):
        return

    app_env = str(getattr(settings, "app_env", "")).strip().lower()
    if app_env != "development":
        raise RuntimeError(
            f"{ENV_VAR}=true is refused because APP_ENV is '{app_env}'. "
            "The development session skips login and works in development only. "
            f"Set {ENV_VAR}=false, or run with APP_ENV=development."
        )

    app_host = str(getattr(settings, "app_host", "")).strip().lower()
    if app_host not in LOOPBACK_HOSTS:
        raise RuntimeError(
            f"{ENV_VAR}=true is refused because APP_HOST is '{app_host}'. "
            "The development session skips login and works on loopback only "
            "(127.0.0.1, localhost, ::1). "
            f"Set {ENV_VAR}=false, or bind the server to a loopback address."
        )


def log_dev_auto_session_warning(settings) -> None:
    """One loud line at startup, so an unauthenticated path is never a surprise."""
    if not dev_auto_session_is_enabled(settings):
        return
    logger.warning(
        "\n"
        "======================================================================\n"
        "  DEV_AUTO_SESSION IS ON: login is skipped on this server.\n"
        "  POST /api/v1/dev/session creates a real 12-hour session for the\n"
        "  owner with no password. Development only, loopback only.\n"
        "  Delete this route when the login screen ships (docs/frontend/LOGIN_LATER.md).\n"
        "======================================================================"
    )
