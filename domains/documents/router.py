"""Document API router (Phase 2/7).

Thin HTTP layer over ``DocumentService`` (never repositories/SQL).

Spec reference: sections 6, 7.7, 17.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from infrastructure.database.session import get_session
from sqlalchemy.ext.asyncio import AsyncSession

from domains.documents.models import DocumentType
from domains.documents.schemas import DocumentCreate, DocumentRead, DocumentUpdate
from domains.documents.service import DocumentError, DocumentService

router = APIRouter(prefix="/documents", tags=["documents"])


def get_service(session: AsyncSession = Depends(get_session)) -> DocumentService:
    return DocumentService(session, source="api")


def _http_error(exc: DocumentError) -> HTTPException:
    code = (
        status.HTTP_404_NOT_FOUND
        if "not found" in str(exc)
        else status.HTTP_400_BAD_REQUEST
    )
    return HTTPException(code, str(exc))


@router.post("", response_model=DocumentRead, status_code=status.HTTP_201_CREATED)
async def create_document(
    payload: DocumentCreate, service: DocumentService = Depends(get_service)
) -> DocumentRead:
    return DocumentRead.model_validate(await service.create_document(payload))


@router.get("", response_model=list[DocumentRead])
async def list_documents(
    doc_type: DocumentType | None = Query(default=None),
    tag: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    service: DocumentService = Depends(get_service),
) -> list[DocumentRead]:
    documents = await service.list_documents(
        doc_type=doc_type, tag=tag, limit=limit, offset=offset
    )
    return [DocumentRead.model_validate(d) for d in documents]


@router.get("/search", response_model=list[DocumentRead])
async def search_documents(
    q: str = Query(min_length=1),
    limit: int = Query(default=20, ge=1, le=100),
    service: DocumentService = Depends(get_service),
) -> list[DocumentRead]:
    try:
        documents = await service.search(q, limit=limit)
    except DocumentError as exc:
        raise _http_error(exc) from exc
    return [DocumentRead.model_validate(d) for d in documents]


@router.get("/{document_id}", response_model=DocumentRead)
async def get_document(
    document_id: uuid.UUID, service: DocumentService = Depends(get_service)
) -> DocumentRead:
    try:
        document = await service.get_document(document_id)
    except DocumentError as exc:
        raise _http_error(exc) from exc
    return DocumentRead.model_validate(document)


@router.patch("/{document_id}", response_model=DocumentRead)
async def update_document(
    document_id: uuid.UUID,
    payload: DocumentUpdate,
    service: DocumentService = Depends(get_service),
) -> DocumentRead:
    try:
        document = await service.update_document(document_id, payload)
    except DocumentError as exc:
        raise _http_error(exc) from exc
    return DocumentRead.model_validate(document)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: uuid.UUID, service: DocumentService = Depends(get_service)
) -> Response:
    try:
        await service.delete_document(document_id)
    except DocumentError as exc:
        raise _http_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
