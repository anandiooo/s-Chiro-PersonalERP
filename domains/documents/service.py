"""Document service -- business logic (Phase 2/7).

Same contract as every other slice: rules here, audit every write (spec 14),
verify by re-reading (spec 15).

Spec reference: sections 7.7, 9, 14, 15.
"""

from __future__ import annotations

import uuid
from typing import Any

from core.audit import write_audit
from sqlalchemy.ext.asyncio import AsyncSession

from domains.documents.models import Document, DocumentType
from domains.documents.repository import DocumentRepository
from domains.documents.schemas import DocumentCreate, DocumentUpdate

_DOCUMENT_FIELDS = (
    "title",
    "doc_type",
    "source",
    "file_ref",
    "tags",
    "text_excerpt",
)


def _norm(value: Any) -> Any:
    """Normalize a value for comparison (enums -> their stored value)."""
    return value.value if hasattr(value, "value") else value


class DocumentError(Exception):
    """Domain error for invalid document operations."""


class DocumentService:
    """Coordinates the document repository, audit and verification."""

    def __init__(self, session: AsyncSession, *, source: str = "api") -> None:
        self.session = session
        self.source = source
        self.documents = DocumentRepository(session)

    # ---- Reads ----
    async def get_document(self, document_id: uuid.UUID) -> Document:
        document = await self.documents.get(document_id)
        if document is None:
            raise DocumentError(f"document not found: {document_id}")
        return document

    async def list_documents(
        self,
        *,
        doc_type: DocumentType | None = None,
        tag: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Document]:
        return await self.documents.list_filtered(
            doc_type=doc_type, tag=tag, limit=limit, offset=offset
        )

    async def search(self, query: str, *, limit: int = 20) -> list[Document]:
        if not query.strip():
            raise DocumentError("search query must not be empty")
        return await self.documents.search(query, limit=limit)

    # ---- Writes ----
    async def create_document(self, data: DocumentCreate) -> Document:
        document = Document(
            title=data.title,
            doc_type=data.doc_type,
            source=data.source,
            file_ref=data.file_ref,
            tags=list(data.tags),
            text_excerpt=data.text_excerpt,
            extra_data={},
        )
        await self.documents.add(document)
        return await self._verify_and_audit(
            document,
            action="documents.create_document",
            arguments=data.model_dump(mode="json"),
            expected={
                "title": data.title,
                "doc_type": data.doc_type,
                "file_ref": data.file_ref,
            },
            changed={"title": data.title, "doc_type": _norm(data.doc_type)},
        )

    async def update_document(
        self, document_id: uuid.UUID, data: DocumentUpdate
    ) -> Document:
        """Apply a partial update (a ``None`` field means "not supplied")."""
        document = await self.get_document(document_id)
        changed = self._apply_update(document, data)
        if not changed:
            raise DocumentError("no updatable fields supplied")
        await self.session.flush()
        return await self._verify_and_audit(
            document,
            action="documents.update_document",
            arguments={"document_id": str(document_id), **data.model_dump(mode="json")},
            expected={field: getattr(document, field) for field in changed},
            changed=changed,
        )

    async def delete_document(self, document_id: uuid.UUID) -> dict[str, str]:
        """Remove the metadata row. Destructive -> high-risk permission at tool level.

        Only the reference is deleted; the underlying file is left in place so a
        mistaken delete never destroys the user's actual document.
        """
        document = await self.get_document(document_id)
        title = document.title
        file_ref = document.file_ref
        await self.session.delete(document)
        await self.session.flush()
        if await self.documents.exists(document_id):
            await write_audit(
                self.session,
                action="documents.delete_document",
                source=self.source,
                entity_type="document",
                entity_id=document_id,
                arguments={"document_id": str(document_id)},
                result={"error": "verification_failed"},
                success=False,
            )
            raise DocumentError("document deletion verification failed: row still present")
        await write_audit(
            self.session,
            action="documents.delete_document",
            source=self.source,
            entity_type="document",
            entity_id=document_id,
            arguments={"document_id": str(document_id)},
            result={"deleted": True, "title": title, "file_ref_kept": file_ref},
        )
        return {"document_id": str(document_id), "title": title}

    # ---- Internals ----
    def _apply_update(self, document: Document, data: DocumentUpdate) -> dict[str, object]:
        changed: dict[str, object] = {}
        for field in _DOCUMENT_FIELDS:
            value = getattr(data, field)
            if value is None or getattr(document, field) == value:
                continue
            setattr(document, field, value)
            changed[field] = _norm(value)
        return changed

    async def _verify_and_audit(
        self,
        document: Document,
        *,
        action: str,
        arguments: dict[str, Any],
        expected: dict[str, Any],
        changed: dict[str, Any],
    ) -> Document:
        """Re-read the row from the DB, compare to intent, then audit (spec 15)."""
        await self.session.refresh(document)
        actual = {field: _norm(getattr(document, field)) for field in expected}
        wanted = {field: _norm(value) for field, value in expected.items()}
        if actual != wanted:
            await write_audit(
                self.session,
                action=action,
                source=self.source,
                entity_type="document",
                entity_id=document.id,
                arguments=arguments,
                result={
                    "error": "verification_failed",
                    "expected": {k: str(v) for k, v in wanted.items()},
                    "actual": {k: str(v) for k, v in actual.items()},
                },
                success=False,
            )
            raise DocumentError(
                f"document verification failed after write: "
                f"expected {wanted}, found {actual}"
            )
        await write_audit(
            self.session,
            action=action,
            source=self.source,
            entity_type="document",
            entity_id=document.id,
            arguments=arguments,
            result={"document_id": str(document.id), "changed": changed},
        )
        return document
