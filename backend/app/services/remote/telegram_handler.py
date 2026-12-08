"""Telegram remote command channel.

The same bot that delivers login OTPs (M2) accepts a fixed allowlist of
commands from the owner. Every command is verified against the configured
owner id before it is dispatched, every attempt is recorded, and anything
outside the allowlist is refused with a message rather than ignored.
"""

from __future__ import annotations

import hmac
import html
import json
import logging
from datetime import timedelta

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timezone import IST_OFFSET, to_ist, utcnow_naive
from app.models.agents import TELEGRAM_RESPONSE_MAX_CHARS, TelegramCommand
from app.repositories.agents import TelegramCommandRepository
from app.repositories.auth import OwnerProfileRepository
from app.repositories.work import ProjectRepository, TaskRepository
from app.services.agents.orchestrator import AgentOrchestrator

logger = logging.getLogger("r_matrix.remote.telegram")

settings = get_settings()

TELEGRAM_API = "https://api.telegram.org"
TELEGRAM_TEXT_LIMIT = 4000

UNAUTHORIZED_TEXT = "Unauthorized."
UNKNOWN_COMMAND_TEXT = "Unknown command. Send /help for available commands."
FAILED_TEXT = "The command could not be completed."

TASK_LIST_LIMIT = 10
PROJECT_LIST_LIMIT = 10
DEADLINE_DAYS = 7
OVERDUE_HEADER = "Overdue"
HOURS_PER_DAY = 24


def _e(value: object) -> str:
    """Escape owner content for Telegram's HTML parse mode."""
    return html.escape(str(value if value is not None else ""), quote=False)


class TelegramCommandHandler:
    """Turns one Telegram update into one recorded command and a reply."""

    # command -> method name on this class
    COMMAND_METHODS = {
        "/today": "_cmd_today",
        "/tasks": "_cmd_tasks",
        "/deadlines": "_cmd_deadlines",
        "/projects": "_cmd_projects",
        "/summary": "_cmd_summary",
        "/help": "_cmd_help",
    }

    def __init__(self) -> None:
        self.commands = TelegramCommandRepository()

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------

    async def handle_update(self, update: dict, db_session: AsyncSession) -> str:
        """Process a Telegram webhook update and return the reply text."""
        extracted = self._extract_message(update)
        if extracted is None:
            return ""
        chat_id, user_id, text = extracted

        parsed = self._parse_command(text)
        if parsed is None:
            return ""
        command, arguments = parsed

        record = TelegramCommand(
            telegram_chat_id=chat_id,
            telegram_user_id=user_id,
            command=command,
            args=(arguments[:500] or None),
            status="received",
        )
        await self.commands.create(db_session, record)
        await db_session.commit()
        record_id = record.id

        owner_id = await self._verify_owner(db_session, user_id)
        if owner_id is None:
            record.status = "denied"
            await db_session.commit()
            # The reason is deliberately not revealed to the sender.
            logger.warning(
                "Telegram command denied: command=%s chat_id=%s",
                command,
                chat_id,
            )
            return UNAUTHORIZED_TEXT

        record.owner_id = owner_id
        await db_session.commit()

        try:
            response = await self._dispatch(db_session, owner_id, command, arguments)
        except Exception as exc:  # noqa: BLE001 - a reply is still owed
            await db_session.rollback()
            await self._mark_failed(db_session, record_id)
            logger.warning(
                "Telegram command failed: command=%s error=%s",
                command,
                type(exc).__name__,
            )
            return FAILED_TEXT

        record.status = "processed"
        record.response_text = response[:TELEGRAM_RESPONSE_MAX_CHARS]
        await db_session.commit()
        return response

    # ------------------------------------------------------------------
    # Parsing and verification
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_message(
        update: object,
    ) -> tuple[str, str, str] | None:
        """(chat_id, user_id, text), or None when this is not a text message."""
        if not isinstance(update, dict):
            return None
        message = update.get("message")
        if not isinstance(message, dict):
            return None

        text = message.get("text")
        if not isinstance(text, str) or not text.strip():
            return None

        chat = message.get("chat")
        sender = message.get("from")
        if not isinstance(chat, dict) or not isinstance(sender, dict):
            return None

        chat_id = chat.get("id")
        user_id = sender.get("id")
        if chat_id is None or user_id is None:
            return None
        return str(chat_id), str(user_id), text.strip()

    @staticmethod
    def _parse_command(text: str) -> tuple[str, str] | None:
        """("/command", "args"), or None when the message is not a command."""
        stripped = text.strip()
        if not stripped.startswith("/"):
            return None

        head, _, tail = stripped.partition(" ")
        # "/help@ThisBot" addresses a bot in a group; the mention is not part
        # of the command name.
        command = head.split("@", 1)[0].lower()
        return command, tail.strip()

    async def _verify_owner(
        self, db_session: AsyncSession, telegram_user_id: str
    ) -> int | None:
        """The owner id behind this Telegram user, or None.

        The sender's Telegram **user id** is the identity: it is compared with
        ``TELEGRAM_OWNER_USER_ID`` when that is set, and otherwise with
        ``TELEGRAM_OWNER_CHAT_ID`` (which is also the chat the OTPs go to).
        With neither configured every command is denied.
        """
        expected = (
            settings.telegram_owner_user_id or settings.telegram_owner_chat_id or ""
        ).strip()
        if not expected:
            return None
        if not hmac.compare_digest(str(telegram_user_id), expected):
            return None

        profile = await OwnerProfileRepository().get_first(db_session)
        return profile.id if profile is not None else None

    async def _mark_failed(self, db_session: AsyncSession, record_id: int) -> None:
        record = await self.commands.get_by_id(db_session, record_id)
        if record is None:  # pragma: no cover - the row was just created
            return
        record.status = "failed"
        record.response_text = FAILED_TEXT
        await db_session.commit()

    # ------------------------------------------------------------------
    # Dispatch
    # ------------------------------------------------------------------

    async def _dispatch(
        self,
        db_session: AsyncSession,
        owner_id: int,
        command: str,
        arguments: str,
    ) -> str:
        method_name = self.COMMAND_METHODS.get(command)
        if method_name is None:
            return UNKNOWN_COMMAND_TEXT

        method = getattr(self, method_name)
        if command == "/help":
            return await method()
        return await method(db_session, owner_id)

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------

    async def _cmd_today(self, db_session: AsyncSession, owner_id: int) -> str:
        """Tasks due today (IST date) and overdue pending tasks."""
        now = utcnow_naive()
        ist_now = now + IST_OFFSET
        end_of_day = ist_now.replace(hour=23, minute=59, second=59, microsecond=0)
        hours_left = max(
            1, int((end_of_day - now).total_seconds() // 3600) + 1
        )

        rows = await TaskRepository().get_due_soon(
            db_session, owner_id, within_hours=hours_left
        )
        overdue = [row for row in rows if row.due_at_utc and row.due_at_utc < now]
        due_today = [row for row in rows if row.due_at_utc and row.due_at_utc >= now]

        lines = [f"<b>Today — {ist_now.strftime('%Y-%m-%d')} IST</b>"]
        if not rows:
            lines.append("Nothing due today and nothing overdue.")
            return "\n".join(lines)

        if due_today:
            lines.append("<b>Due today</b>")
            lines.extend(
                f"- #{row.id} {_e(row.title)} — {_e(to_ist(row.due_at_utc))}"
                for row in due_today
            )
        if overdue:
            lines.append(f"<b>{OVERDUE_HEADER}</b>")
            lines.extend(
                f"- #{row.id} {_e(row.title)} — {_e(to_ist(row.due_at_utc))}"
                for row in overdue
            )
        if not due_today:
            lines.insert(1, "Nothing due later today.")
        return "\n".join(lines)

    async def _cmd_tasks(self, db_session: AsyncSession, owner_id: int) -> str:
        """Up to 10 pending tasks with due dates in IST."""
        rows = await TaskRepository().get_by_owner(
            db_session, owner_id, status="pending", limit=TASK_LIST_LIMIT
        )
        if not rows:
            return "<b>Pending tasks</b>\nNo pending tasks."

        lines = [f"<b>Pending tasks ({len(rows)})</b>"]
        for row in rows:
            due = to_ist(row.due_at_utc) or "no due date"
            lines.append(f"- #{row.id} {_e(row.title)} — {_e(due)}")
        return "\n".join(lines)

    async def _cmd_deadlines(self, db_session: AsyncSession, owner_id: int) -> str:
        """Tasks due in the next 7 days."""
        now = utcnow_naive()
        rows = await TaskRepository().get_due_soon(
            db_session, owner_id, within_hours=DEADLINE_DAYS * HOURS_PER_DAY
        )
        horizon = now + timedelta(days=DEADLINE_DAYS)
        upcoming = [
            row
            for row in rows
            if row.due_at_utc is not None and now <= row.due_at_utc <= horizon
        ]
        overdue = [row for row in rows if row.due_at_utc and row.due_at_utc < now]

        lines = [f"<b>Deadlines — next {DEADLINE_DAYS} days</b>"]
        if not upcoming:
            lines.append("No tasks due in the next 7 days.")
        else:
            lines.extend(
                f"- #{row.id} {_e(row.title)} — {_e(to_ist(row.due_at_utc))}"
                for row in upcoming
            )
        if overdue:
            lines.append(f"<b>{OVERDUE_HEADER} ({len(overdue)})</b>")
            lines.extend(
                f"- #{row.id} {_e(row.title)} — {_e(to_ist(row.due_at_utc))}"
                for row in overdue
            )
        return "\n".join(lines)

    async def _cmd_projects(self, db_session: AsyncSession, owner_id: int) -> str:
        """Active projects with status and priority."""
        rows = await ProjectRepository().get_by_owner(
            db_session, owner_id, limit=PROJECT_LIST_LIMIT
        )
        if not rows:
            return "<b>Projects</b>\nNo active projects."

        lines = [f"<b>Projects ({len(rows)})</b>"]
        lines.extend(
            f"- {_e(row.name)} — {_e(row.status)} / {_e(row.priority)}"
            for row in rows
        )
        return "\n".join(lines)

    async def _cmd_summary(self, db_session: AsyncSession, owner_id: int) -> str:
        """Run the daily_summary agent and return its summary text."""
        agent_run = await AgentOrchestrator().run(
            db_session,
            owner_id,
            "daily_summary",
            {},
            source="telegram",
        )
        if agent_run.status != "completed" or not agent_run.result_data:
            return f"Summary could not be generated (status: {_e(agent_run.status)})."

        try:
            result = json.loads(agent_run.result_data)
        except ValueError:
            return "Summary could not be generated (unreadable result)."

        summary = result.get("summary") if isinstance(result, dict) else None
        return _e(summary) if summary else "Summary produced no text."

    async def _cmd_help(self) -> str:
        """Formatted list of supported commands."""
        return "\n".join(
            [
                "<b>R Matrix remote commands</b>",
                "/today — tasks due today and overdue",
                "/tasks — all pending tasks (up to 10)",
                "/deadlines — tasks due in the next 7 days",
                "/projects — active projects",
                "/summary — today's summary from the daily_summary agent",
                "/help — this list",
            ]
        )

    # ------------------------------------------------------------------
    # Delivery
    # ------------------------------------------------------------------

    async def _send_response(self, chat_id: str, text: str) -> None:
        """Send a reply through the Telegram Bot API.

        Best effort: a delivery problem is logged by error type only. The bot
        token and the message text never reach the log.
        """
        token = (settings.telegram_bot_token or "").strip()
        if not token:
            logger.warning("Telegram reply skipped: bot token not configured")
            return

        url = f"{TELEGRAM_API}/bot{token}/sendMessage"
        body = {
            "chat_id": chat_id,
            "text": text[:TELEGRAM_TEXT_LIMIT],
            "parse_mode": "HTML",
        }
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(url, json=body)
        except Exception as exc:  # noqa: BLE001 - delivery is best effort
            logger.warning("Telegram reply failed: %s", type(exc).__name__)
            return

        if response.status_code >= 400:
            logger.warning("Telegram reply rejected: status=%s", response.status_code)
