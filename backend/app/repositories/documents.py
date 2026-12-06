from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import utcnow_naive
from app.models.documents import Document, DocumentChunk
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
