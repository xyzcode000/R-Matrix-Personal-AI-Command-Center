from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PKMixin, TimestampMixin

DOCUMENT_STATUSES = ("uploaded", "processing", "ready", "failed", "deleted")
CHUNK_INDEX_STATUSES = ("pending", "indexed", "skipped")


class Document(Base, PKMixin, TimestampMixin):
    """An uploaded, owner-private file plus its processing state.

    The bytes live under ``file_storage_root`` on this machine; the row only
    records where they are and what the pipeline made of them.
    """

    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_owner_status", "owner_id", "status"),
    )

    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owner_profiles.id"),
        nullable=False,
        index=True,
    )
    # Original upload name; kept verbatim for provenance.
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    # Editable friendly name shown in the vault.
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # SHA-256 hex digest of the stored bytes.
    checksum: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    # Absolute path to the stored file.
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    # "uploaded", "processing", "ready", "failed" or "deleted".
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="uploaded"
    )
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class DocumentChunk(Base, PKMixin, TimestampMixin):
    """One retrievable slice of a document's text, with its citation anchor."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        Index("ix_document_chunks_document_chunk", "document_id", "chunk_index"),
        Index("ix_document_chunks_owner_index_status", "owner_id", "index_status"),
    )

    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id"),
        nullable=False,
        index=True,
    )
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owner_profiles.id"),
        nullable=False,
    )
    # 1-based page/slide/sheet number; None only if a format has no pages.
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 0-based position within the document.
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Slide title, sheet name, heading, etc.
    section_hint: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # "pending", "indexed" or "skipped".
    index_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending"
    )
    # True when this chunk came from OCR rather than embedded text.
    # None means the extractor could not say (documents indexed before M9.5).
    from_ocr: Mapped[bool | None] = mapped_column(Boolean, nullable=True)


class ChunkEmbedding(Base, PKMixin, TimestampMixin):
    """One chunk's vector for one embedding model, stored as raw float32.

    Vectors live in SQLite instead of a separate vector service: one owner and
    a few thousand chunks make a brute-force cosine scan cheap.
    """

    __tablename__ = "chunk_embeddings"
    __table_args__ = (
        # One vector per chunk per model, so a model change never mixes spaces.
        Index("ix_chunk_embeddings_chunk_model", "chunk_id", "model", unique=True),
        Index("ix_chunk_embeddings_owner_model", "owner_id", "model"),
    )

    chunk_id: Mapped[int] = mapped_column(
        ForeignKey("document_chunks.id"),
        nullable=False,
    )
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owner_profiles.id"),
        nullable=False,
    )
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    dim: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Little-endian float32 values, dim * 4 bytes long.
    vector: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
