"""Tests for the Documents domain (Phase 2/7)."""

from __future__ import annotations

import pytest
from core.audit import AuditLog
from domains.documents.models import DocumentType
from domains.documents.schemas import DocumentCreate, DocumentUpdate
from domains.documents.service import DocumentError, DocumentService
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _audit_actions(session: AsyncSession) -> list[str]:
    result = await session.execute(select(AuditLog.action))
    return list(result.scalars().all())


async def test_create_document_stores_a_reference_not_the_file(
    db_session: AsyncSession,
) -> None:
    service = DocumentService(db_session)
    document = await service.create_document(
        DocumentCreate(
            title="Contract 2026",
            doc_type=DocumentType.CONTRACT,
            file_ref="/mnt/ext-hdd/docs/contract-2026.pdf",
            tags=["legal", "2026"],
            text_excerpt="This agreement is made between...",
        )
    )

    assert document.title == "Contract 2026"
    assert document.doc_type is DocumentType.CONTRACT
    assert document.file_ref == "/mnt/ext-hdd/docs/contract-2026.pdf"
    assert document.tags == ["legal", "2026"]
    assert "documents.create_document" in await _audit_actions(db_session)


async def test_list_documents_filters(db_session: AsyncSession) -> None:
    service = DocumentService(db_session)
    await service.create_document(
        DocumentCreate(title="Invoice A", doc_type=DocumentType.INVOICE, tags=["finance"])
    )
    await service.create_document(
        DocumentCreate(title="Note B", doc_type=DocumentType.NOTE, tags=["personal"])
    )

    assert len(await service.list_documents()) == 2
    invoices = await service.list_documents(doc_type=DocumentType.INVOICE)
    assert [d.title for d in invoices] == ["Invoice A"]
    tagged = await service.list_documents(tag="personal")
    assert [d.title for d in tagged] == ["Note B"]


async def test_search_matches_title_and_excerpt(db_session: AsyncSession) -> None:
    service = DocumentService(db_session)
    await service.create_document(
        DocumentCreate(title="Contract 2026", text_excerpt="payment terms net 30")
    )
    await service.create_document(DocumentCreate(title="Grocery list"))

    assert [d.title for d in await service.search("contract")] == ["Contract 2026"]
    assert [d.title for d in await service.search("net 30")] == ["Contract 2026"]
    assert await service.search("nothing here") == []

    with pytest.raises(DocumentError):
        await service.search("   ")


async def test_update_and_delete_document(db_session: AsyncSession) -> None:
    service = DocumentService(db_session)
    document = await service.create_document(DocumentCreate(title="Draft note"))

    updated = await service.update_document(
        document.id, DocumentUpdate(title="Final note", tags=["done"])
    )
    assert updated.title == "Final note"
    assert updated.tags == ["done"]
    assert "documents.update_document" in await _audit_actions(db_session)

    with pytest.raises(DocumentError):
        await service.update_document(document.id, DocumentUpdate())

    result = await service.delete_document(document.id)
    assert result["title"] == "Final note"
    assert await service.list_documents() == []
    assert "documents.delete_document" in await _audit_actions(db_session)


async def test_unknown_document_raises(db_session: AsyncSession) -> None:
    import uuid

    service = DocumentService(db_session)
    with pytest.raises(DocumentError, match="not found"):
        await service.get_document(uuid.uuid4())


async def test_documents_http_flow(client: AsyncClient) -> None:
    created = await client.post(
        "/api/v1/documents",
        json={
            "title": "Contract 2026",
            "doc_type": "contract",
            "file_ref": "/mnt/ext-hdd/contract.pdf",
            "tags": ["legal"],
        },
    )
    assert created.status_code == 201
    document_id = created.json()["id"]

    listed = await client.get("/api/v1/documents", params={"doc_type": "contract"})
    assert [d["title"] for d in listed.json()] == ["Contract 2026"]

    found = await client.get("/api/v1/documents/search", params={"q": "contract"})
    assert [d["title"] for d in found.json()] == ["Contract 2026"]

    patched = await client.patch(
        f"/api/v1/documents/{document_id}", json={"title": "Contract 2026 v2"}
    )
    assert patched.json()["title"] == "Contract 2026 v2"

    assert (await client.delete(f"/api/v1/documents/{document_id}")).status_code == 204
    assert (await client.get(f"/api/v1/documents/{document_id}")).status_code == 404
