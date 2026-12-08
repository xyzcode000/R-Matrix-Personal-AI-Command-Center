from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PKMixin, TimestampMixin

# Every status an agent run can hold.
AGENT_RUN_STATUSES = (
    "created",
    "queued",
    "running",
    "awaiting_approval",
    "completed",
    "failed",
    "cancelled",
)
# A run in one of these states has finished and can never be cancelled.
FINISHED_AGENT_RUN_STATUSES = ("completed", "failed", "cancelled")
# Only these may be cancelled by the owner.
CANCELLABLE_AGENT_RUN_STATUSES = (
    "created",
    "queued",
    "running",
    "awaiting_approval",
)
AGENT_RUN_SOURCES = ("api", "telegram", "scheduled")

TELEGRAM_COMMAND_STATUSES = ("received", "processed", "denied", "failed")
# The column is free text; the response kept there is a truncated copy.
TELEGRAM_RESPONSE_MAX_CHARS = 500


class AgentRun(Base, PKMixin, TimestampMixin):
    """One execution of a registered agent workflow.

    The row is the durable record of the run: it is written before the handler
    starts and updated as the run progresses, so a finished, failed or waiting
    run is never lost with the process that ran it.
    """

    __tablename__ = "agent_runs"
    __table_args__ = (
        Index("ix_agent_runs_owner_status", "owner_id", "status"),
        Index("ix_agent_runs_owner_agent_name", "owner_id", "agent_name"),
    )

    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owner_profiles.id"),
        nullable=False,
        index=True,
    )
    agent_name: Mapped[str] = mapped_column(String(100), nullable=False)
    # "created", "queued", "running", "awaiting_approval", "completed",
    # "failed" or "cancelled".
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="created"
    )
    # JSON string of the agent input. Never logged, never echoed back raw.
    input_data: Mapped[str] = mapped_column(Text, nullable=False)
    # JSON string of the final result.
    result_data: Mapped[str | None] = mapped_column(Text, nullable=True)
    # JSON array of step records: which tool ran, and whether it succeeded.
    steps_log: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # "api", "telegram" or "scheduled".
    source: Mapped[str] = mapped_column(String(30), nullable=False, default="api")


class TelegramCommand(Base, PKMixin, TimestampMixin):
    """One command attempt that arrived through the Telegram channel.

    A denied attempt is recorded too: the audit trail of remote access is the
    point, so refused senders leave a row just like accepted ones.
    """

    __tablename__ = "telegram_commands"
    __table_args__ = (
        Index("ix_telegram_commands_chat_created", "telegram_chat_id", "created_at"),
    )

    # Null when the sender is not recognised as the owner.
    owner_id: Mapped[int | None] = mapped_column(
        ForeignKey("owner_profiles.id"),
        nullable=True,
    )
    telegram_chat_id: Mapped[str] = mapped_column(String(50), nullable=False)
    telegram_user_id: Mapped[str] = mapped_column(String(50), nullable=False)
    command: Mapped[str] = mapped_column(String(50), nullable=False)
    args: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Truncated copy of what was sent back to the chat.
    response_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "received", "processed", "denied" or "failed".
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="received"
    )
