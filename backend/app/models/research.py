from __future__ import annotations

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PKMixin, TimestampMixin

RESEARCH_STATUSES = ("running", "completed", "failed")
SEARCH_DEPTHS = ("basic", "advanced")


class ResearchQuery(Base, PKMixin, TimestampMixin):
    """One web research request and what became of it.

    The query text is owner-private content: it is stored for the owner's own
    history but never written to logs.
    """

    __tablename__ = "research_queries"
    __table_args__ = (
        Index("ix_research_queries_owner_status", "owner_id", "status"),
        Index("ix_research_queries_owner_created", "owner_id", "created_at"),
    )

    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owner_profiles.id"),
        nullable=False,
        index=True,
    )
    query: Mapped[str] = mapped_column(Text, nullable=False)
    # "tavily" today; the column is what makes the provider replaceable.
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    # "running", "completed" or "failed".
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="running"
    )
    result_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_results: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    # "basic" or "advanced".
    search_depth: Mapped[str] = mapped_column(
        String(20), nullable=False, default="basic"
    )
    # Whether the provider returned full page text alongside each snippet.
    include_content: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Safe, provider-side description only; never the query text.
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class ResearchResult(Base, PKMixin, TimestampMixin):
    """One web result, kept with its citation anchor and ranking position."""

    __tablename__ = "research_results"
    __table_args__ = (
        Index("ix_research_results_query_position", "query_id", "position"),
        Index("ix_research_results_owner_query", "owner_id", "query_id"),
    )

    query_id: Mapped[int] = mapped_column(
        ForeignKey("research_queries.id"),
        nullable=False,
        index=True,
    )
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owner_profiles.id"),
        nullable=False,
    )
    # 1-based rank, so "[1]" in an answer matches the stored order.
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    title: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    domain: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    snippet: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Full page text, only when the run asked for it.
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Provider relevance score, passed through unscaled.
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # Provider-reported publication date as text; formats vary by source.
    published_date: Mapped[str | None] = mapped_column(String(50), nullable=True)
