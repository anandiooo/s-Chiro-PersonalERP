"""Document ORM models (Phase 2/7).

Spec 7.7 is explicit: do NOT store large binary files in PostgreSQL. A document
row holds *metadata* plus a reference to where the file actually lives
(filesystem path or object-storage key), and optionally a short extracted-text
excerpt for search.

Embeddings for documents live in the shared memory store rather than as a second
vector column here -- one retrieval path, not two.

Spec reference: sections 7.7, 18, 22.
"""

from __future__ import annotations

import enum

from core.db_base import BaseModel, enum_values
from sqlalchemy import JSON, Enum, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

# JSONB on PostgreSQL, generic JSON elsewhere (e.g. SQLite in tests).
JSONType = JSON().with_variant(JSONB(), "postgresql")


class DocumentType(enum.StrEnum):
    """Coarse classification of a stored document."""

    INVOICE = "invoice"
    RECEIPT = "receipt"
    CONTRACT = "contract"
    REPORT = "report"
    NOTE = "note"
    OTHER = "other"


class Document(BaseModel):
    """Metadata about a document stored outside the database."""

    __tablename__ = "documents"

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    doc_type: Mapped[DocumentType] = mapped_column(
        Enum(DocumentType, name="document_type", values_callable=enum_values),
        nullable=False,
        default=DocumentType.OTHER,
    )
    source: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # A path or object-storage key -- never the file itself.
    file_ref: Mapped[str | None] = mapped_column(String(500), nullable=True)
    tags: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    text_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    extra_data: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)

    __table_args__ = (
        Index("ix_documents_doc_type", "doc_type"),
        Index("ix_documents_title", "title"),
    )
