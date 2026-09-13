"""Document repository (Phase 2/7).

Title search happens in SQL and is bounded -- never ship the whole table to the
caller (spec section 9).

Spec reference: sections 6, 9, 18.
"""

from __future__ import annotations

from core.repository import BaseRepository
from sqlalchemy import or_, select

from domains.documents.models import Document, DocumentType


class DocumentRepository(BaseRepository[Document]):
    """Queries for documents."""

    model = Document

    async def list_filtered(
        self,
        *,
        doc_type: DocumentType | None = None,
        tag: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Document]:
        stmt = select(Document)
        if doc_type is not None:
            stmt = stmt.where(Document.doc_type == doc_type)
        stmt = stmt.order_by(Document.created_at.desc()).limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        documents = list(result.scalars().all())
        if tag is not None:
            # JSON containment differs per dialect; a bounded in-Python filter over
            # an already-limited page keeps behaviour identical everywhere.
            documents = [d for d in documents if tag in (d.tags or [])]
        return documents

    async def search(self, query: str, *, limit: int = 20) -> list[Document]:
        """Match the query against the title or the extracted-text excerpt."""
        pattern = f"%{query.strip()}%"
        result = await self.session.execute(
            select(Document)
            .where(
                or_(
                    Document.title.ilike(pattern),
                    Document.text_excerpt.ilike(pattern),
                )
            )
            .order_by(Document.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())
