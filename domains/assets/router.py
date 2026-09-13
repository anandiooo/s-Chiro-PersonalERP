"""Asset API router (Phase 2).

Thin HTTP layer over ``AssetService`` (never repositories/SQL).

Spec reference: sections 6, 17.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from infrastructure.database.session import get_session
from sqlalchemy.ext.asyncio import AsyncSession

from domains.assets.models import AssetCategory
from domains.assets.schemas import AssetCreate, AssetRead, AssetSummary, AssetUpdate
from domains.assets.service import AssetError, AssetService

router = APIRouter(prefix="/assets", tags=["assets"])


def get_service(session: AsyncSession = Depends(get_session)) -> AssetService:
    return AssetService(session, source="api")


def _http_error(exc: AssetError) -> HTTPException:
    code = (
        status.HTTP_404_NOT_FOUND
        if "not found" in str(exc)
        else status.HTTP_400_BAD_REQUEST
    )
    return HTTPException(code, str(exc))


@router.post("", response_model=AssetRead, status_code=status.HTTP_201_CREATED)
async def create_asset(
    payload: AssetCreate, service: AssetService = Depends(get_service)
) -> AssetRead:
    asset = await service.create_asset(payload)
    return AssetRead.model_validate(asset)


@router.get("", response_model=list[AssetRead])
async def list_assets(
    category: AssetCategory | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    service: AssetService = Depends(get_service),
) -> list[AssetRead]:
    assets = await service.list_assets(category=category, limit=limit, offset=offset)
    return [AssetRead.model_validate(a) for a in assets]


@router.get("/summary", response_model=AssetSummary)
async def get_summary(service: AssetService = Depends(get_service)) -> AssetSummary:
    return await service.get_summary()


@router.get("/{asset_id}", response_model=AssetRead)
async def get_asset(
    asset_id: uuid.UUID, service: AssetService = Depends(get_service)
) -> AssetRead:
    try:
        asset = await service.get_asset(asset_id)
    except AssetError as exc:
        raise _http_error(exc) from exc
    return AssetRead.model_validate(asset)


@router.patch("/{asset_id}", response_model=AssetRead)
async def update_asset(
    asset_id: uuid.UUID,
    payload: AssetUpdate,
    service: AssetService = Depends(get_service),
) -> AssetRead:
    try:
        asset = await service.update_asset(asset_id, payload)
    except AssetError as exc:
        raise _http_error(exc) from exc
    return AssetRead.model_validate(asset)


@router.delete("/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_asset(
    asset_id: uuid.UUID, service: AssetService = Depends(get_service)
) -> Response:
    try:
        await service.delete_asset(asset_id)
    except AssetError as exc:
        raise _http_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
