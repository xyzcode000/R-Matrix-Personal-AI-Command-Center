from __future__ import annotations

from sqlalchemy import case, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import utcnow_naive
from app.models.documents import ChunkEmbedding, Document, DocumentChunk
from app.repositories.base import BaseRepository


class DocumentRepository(BaseRepository[Document]):
    """Owner-scoped access to documents. Soft-deleted rows are invisible."""

    def __init__(self) -> None:
        super().__init__(Document)

    async def get_by_owner(
        self,
        session: AsyncSession,
        owner_id: int,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Document]:
        statement = select(Document).where(
            Document.owner_id == owner_id,
            Document.deleted_at.is_(None),
        )
        if status is not None:
            statement = statement.where(Document.status == status)

        statement = (
            statement.order_by(Document.created_at.desc(), Document.id.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def get_by_id_and_owner(
        self,
        session: AsyncSession,
        id: int,  # noqa: A002 - mirrors the API parameter name
        owner_id: int,
    ) -> Document | None:
        statement = select(Document).where(
            Document.id == id,
            Document.owner_id == owner_id,
            Document.deleted_at.is_(None),
        )
        result = await session.execute(statement)
        return result.scalars().first()

    async def get_many_by_ids(
        self,
        session: AsyncSession,
        owner_id: int,
        ids: list[int],
    ) -> list[Document]:
        """Live documents of this owner among ``ids``; others are not found."""
        if not ids:
            return []
        statement = select(Document).where(
            Document.owner_id == owner_id,
            Document.id.in_(ids),
            Document.deleted_at.is_(None),
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def mark_processing(self, session: AsyncSession, doc: Document) -> None:
        doc.status = "processing"
        doc.error_message = None
        await session.flush()

    async def mark_ready(
        self,
        session: AsyncSession,
        doc: Document,
        page_count: int,
        chunk_count: int,
    ) -> None:
        doc.status = "ready"
        doc.page_count = page_count
        doc.chunk_count = chunk_count
        doc.error_message = None
        await session.flush()

    async def mark_failed(
        self,
        session: AsyncSession,
        doc: Document,
        error: str,
    ) -> None:
        doc.status = "failed"
        # Truncated: the column is free text and the message is diagnostic only.
        doc.error_message = (error or "")[:1000]
        await session.flush()

    async def soft_delete(self, session: AsyncSession, doc: Document) -> None:
        doc.deleted_at = utcnow_naive()
        doc.status = "deleted"
        await session.flush()


class DocumentChunkRepository(BaseRepository[DocumentChunk]):
    """Access to extracted text chunks and their citations."""

    def __init__(self) -> None:
        super().__init__(DocumentChunk)

    async def get_by_document(
        self,
        session: AsyncSession,
        document_id: int,
        limit: int = 500,
        offset: int = 0,
    ) -> list[DocumentChunk]:
        statement = (
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .order_by(DocumentChunk.chunk_index.asc())
            .limit(limit)
            .offset(offset)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def get_by_page(
        self,
        session: AsyncSession,
        document_id: int,
        page_number: int,
    ) -> list[DocumentChunk]:
        statement = (
            select(DocumentChunk)
            .where(
                DocumentChunk.document_id == document_id,
                DocumentChunk.page_number == page_number,
            )
            .order_by(DocumentChunk.chunk_index.asc())
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def search_content(
        self,
        session: AsyncSession,
        owner_id: int,
        query: str,
        document_id: int | None = None,
        limit: int = 10,
    ) -> list[DocumentChunk]:
        """Case-insensitive substring search over indexed, live chunks."""
        term = (query or "").strip()
        if not term:
            return []

        statement = (
            select(DocumentChunk)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(
                DocumentChunk.owner_id == owner_id,
                DocumentChunk.index_status == "indexed",
                Document.deleted_at.is_(None),
                func.lower(DocumentChunk.content).like(f"%{term.lower()}%"),
            )
        )
        if document_id is not None:
            statement = statement.where(DocumentChunk.document_id == document_id)

        statement = statement.order_by(
            DocumentChunk.document_id.asc(),
            DocumentChunk.chunk_index.asc(),
        ).limit(limit)
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def delete_by_document(
        self,
        session: AsyncSession,
        document_id: int,
    ) -> int:
        statement = delete(DocumentChunk).where(
            DocumentChunk.document_id == document_id
        )
        result = await session.execute(statement)
        await session.flush()
        return int(result.rowcount or 0)

    async def mark_indexed(
        self,
        session: AsyncSession,
        chunk: DocumentChunk,
    ) -> None:
        chunk.index_status = "indexed"
        await session.flush()

    async def has_live_chunks(
        self,
        session: AsyncSession,
        owner_id: int,
        document_ids: list[int] | None = None,
    ) -> bool:
        """True when this owner has at least one indexed chunk in a live document."""
        statement = (
            select(DocumentChunk.id)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(
                DocumentChunk.owner_id == owner_id,
                DocumentChunk.index_status == "indexed",
                Document.deleted_at.is_(None),
            )
        )
        if document_ids:
            statement = statement.where(DocumentChunk.document_id.in_(document_ids))
        result = await session.execute(statement.limit(1))
        return result.first() is not None

    async def get_live_by_owner(
        self,
        session: AsyncSession,
        owner_id: int,
        document_id: int | None = None,
        limit: int = 5000,
    ) -> list[DocumentChunk]:
        """Indexed chunks of live documents, in document order."""
        statement = (
            select(DocumentChunk)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(
                DocumentChunk.owner_id == owner_id,
                DocumentChunk.index_status == "indexed",
                Document.deleted_at.is_(None),
            )
        )
        if document_id is not None:
            statement = statement.where(DocumentChunk.document_id == document_id)
        statement = statement.order_by(
            DocumentChunk.document_id.asc(), DocumentChunk.chunk_index.asc()
        ).limit(limit)
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def ocr_flags_by_document(
        self,
        session: AsyncSession,
        owner_id: int,
        document_ids: list[int],
    ) -> dict[int, bool | None]:
        """Per document: True if any chunk is OCR, None if all are unknown."""
        if not document_ids:
            return {}

        statement = (
            select(
                DocumentChunk.document_id,
                func.count(DocumentChunk.id),
                func.sum(
                    case((DocumentChunk.from_ocr.is_(True), 1), else_=0)
                ),
                func.sum(
                    case((DocumentChunk.from_ocr.is_(None), 1), else_=0)
                ),
            )
            .where(
                DocumentChunk.owner_id == owner_id,
                DocumentChunk.document_id.in_(document_ids),
            )
            .group_by(DocumentChunk.document_id)
        )
        result = await session.execute(statement)
        flags: dict[int, bool | None] = {}
        for document_id, total, ocr_count, unknown_count in result.all():
            if int(unknown_count or 0) == int(total or 0):
                flags[int(document_id)] = None
            else:
                flags[int(document_id)] = bool(ocr_count and int(ocr_count) > 0)
        return flags


class ChunkEmbeddingRepository(BaseRepository[ChunkEmbedding]):
    """Vectors for chunks, one per chunk per model."""

    def __init__(self) -> None:
        super().__init__(ChunkEmbedding)

    async def get_by_chunk_ids(
        self,
        session: AsyncSession,
        chunk_ids: list[int],
        model: str,
    ) -> dict[int, ChunkEmbedding]:
        if not chunk_ids:
            return {}
        statement = select(ChunkEmbedding).where(
            ChunkEmbedding.chunk_id.in_(chunk_ids),
            ChunkEmbedding.model == model,
        )
        result = await session.execute(statement)
        return {row.chunk_id: row for row in result.scalars().all()}

    async def upsert(
        self,
        session: AsyncSession,
        chunk_id: int,
        owner_id: int,
        model: str,
        dim: int,
        vector: bytes,
    ) -> None:
        """Insert or replace the vector for one chunk and model."""
        existing = await self.get_by_chunk_ids(session, [chunk_id], model)
        row = existing.get(chunk_id)
        if row is None:
            await self.create(
                session,
                ChunkEmbedding(
                    chunk_id=chunk_id,
                    owner_id=owner_id,
                    model=model,
                    dim=dim,
                    vector=vector,
                ),
            )
            return
        row.owner_id = owner_id
        row.dim = dim
        row.vector = vector
        await session.flush()

    async def has_vectors(
        self,
        session: AsyncSession,
        owner_id: int,
        model: str,
        document_ids: list[int] | None = None,
    ) -> bool:
        """True when at least one live chunk has a vector for this model."""
        statement = (
            select(ChunkEmbedding.id)
            .join(DocumentChunk, DocumentChunk.id == ChunkEmbedding.chunk_id)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(
                ChunkEmbedding.owner_id == owner_id,
                ChunkEmbedding.model == model,
                DocumentChunk.index_status == "indexed",
                Document.deleted_at.is_(None),
            )
        )
        if document_ids:
            statement = statement.where(DocumentChunk.document_id.in_(document_ids))
        result = await session.execute(statement.limit(1))
        return result.first() is not None

    async def list_owner_vectors(
        self,
        session: AsyncSession,
        owner_id: int,
        model: str,
        document_ids: list[int] | None = None,
        limit: int = 5000,
    ) -> list[tuple[ChunkEmbedding, DocumentChunk]]:
        """Vectors joined to their chunk, for live documents only."""
        statement = (
            select(ChunkEmbedding, DocumentChunk)
            .join(DocumentChunk, DocumentChunk.id == ChunkEmbedding.chunk_id)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(
                ChunkEmbedding.owner_id == owner_id,
                ChunkEmbedding.model == model,
                DocumentChunk.index_status == "indexed",
                Document.deleted_at.is_(None),
            )
        )
        if document_ids:
            statement = statement.where(DocumentChunk.document_id.in_(document_ids))
        statement = statement.limit(limit)
        result = await session.execute(statement)
        return [(row[0], row[1]) for row in result.all()]

    async def count_by_document(
        self,
        session: AsyncSession,
        owner_id: int,
        model: str,
        document_ids: list[int],
    ) -> dict[int, int]:
        """How many chunks of each document have a vector for this model."""
        if not document_ids:
            return {}
        statement = (
            select(DocumentChunk.document_id, func.count(ChunkEmbedding.id))
            .join(ChunkEmbedding, ChunkEmbedding.chunk_id == DocumentChunk.id)
            .where(
                ChunkEmbedding.owner_id == owner_id,
                ChunkEmbedding.model == model,
                DocumentChunk.document_id.in_(document_ids),
            )
            .group_by(DocumentChunk.document_id)
        )
        result = await session.execute(statement)
        return {int(row[0]): int(row[1] or 0) for row in result.all()}

    async def delete_by_document(
        self,
        session: AsyncSession,
        document_id: int,
    ) -> int:
        """Drop every vector whose chunk belongs to this document."""
        chunk_ids = select(DocumentChunk.id).where(
            DocumentChunk.document_id == document_id
        )
        statement = delete(ChunkEmbedding).where(
            ChunkEmbedding.chunk_id.in_(chunk_ids)
        )
        result = await session.execute(statement)
        await session.flush()
        return int(result.rowcount or 0)
