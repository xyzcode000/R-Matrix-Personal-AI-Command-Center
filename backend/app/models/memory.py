from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PKMixin, TimestampMixin

# The only values the API, extractor and queries accept.
MEMORY_CATEGORIES = ("profile", "project", "preference", "fact", "temporary")
APPROVAL_STATES = ("pending", "approved", "rejected")
SOURCE_TYPES = ("conversation", "document", "manual")
EMBEDDING_STATES = ("pending", "done", "skipped")


class MemoryItem(Base, PKMixin, TimestampMixin):
    """One curated memory the owner has (or may) accept permanently.

    A memory is never a raw transcript: it is a single stated fact plus its
    provenance, a confidence score and an approval state. Nothing here is
    injected into a prompt until ``approval_state == "approved"``.
    """

    __tablename__ = "memory_items"
    __table_args__ = (
        Index("ix_memory_items_owner_approval_state", "owner_id", "approval_state"),
        Index("ix_memory_items_owner_category", "owner_id", "category"),
    )

    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owner_profiles.id"),
        nullable=False,
        index=True,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # "profile", "project", "preference", "fact" or "temporary".
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    # "conversation", "document" or "manual".
    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    # conversation_id or document_id; null for manual entries.
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Human-readable provenance such as "messages 4" or "page 3".
    source_detail: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # 0.0 - 1.0; manual entries default to full confidence.
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    # "pending", "approved" or "rejected".
    approval_state: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Only "temporary" items expire; every query excludes past expiry.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # "pending", "done" or "skipped"; embeddings arrive in a later milestone.
    embedding_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
    )
