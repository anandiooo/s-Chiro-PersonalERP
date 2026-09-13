"""Document Pydantic schemas (Phase 2/7).

Spec reference: sections 7.7, 17.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from core.schemas import BaseSchema
from pydantic import Field

from domains.documents.models import DocumentType


class DocumentCreate(BaseSchema):
    title: str = Field(min_length=1, max_length=200)
    doc_type: DocumentType = DocumentType.OTHER
    source: str | None = Field(default=None, max_length=120)
    file_ref: str | None = Field(
        default=None, max_length=500, description="Path or object-storage key."
    )
    tags: list[str] = Field(default_factory=list, max_length=20)
    text_excerpt: str | None = None


class DocumentUpdate(BaseSchema):
    """Partial update -- only the supplied fields are changed."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    doc_type: DocumentType | None = None
    source: str | None = Field(default=None, max_length=120)
    file_ref: str | None = Field(default=None, max_length=500)
    tags: list[str] | None = Field(default=None, max_length=20)
    text_excerpt: str | None = None


class DocumentRead(BaseSchema):
    id: uuid.UUID
    title: str
    doc_type: DocumentType
    source: str | None
    file_ref: str | None
    tags: list[str]
    text_excerpt: str | None
    created_at: datetime
    updated_at: datetime
