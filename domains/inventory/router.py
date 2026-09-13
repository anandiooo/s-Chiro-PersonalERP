"""Inventory API router (Phase 2).

Thin HTTP layer over ``InventoryService`` (never repositories/SQL).

Spec reference: sections 6, 17.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from infrastructure.database.session import get_session
from sqlalchemy.ext.asyncio import AsyncSession

from domains.inventory.schemas import (
    InventoryItemCreate,
    InventoryItemRead,
    InventoryItemUpdate,
    QuantityAmount,
    QuantityDelta,
    SetQuantity,
)
from domains.inventory.service import InventoryError, InventoryService

router = APIRouter(prefix="/inventory", tags=["inventory"])


def get_service(session: AsyncSession = Depends(get_session)) -> InventoryService:
    return InventoryService(session, source="api")


def _http_error(exc: InventoryError) -> HTTPException:
    code = (
        status.HTTP_404_NOT_FOUND
        if "not found" in str(exc)
        else status.HTTP_400_BAD_REQUEST
    )
    return HTTPException(code, str(exc))


@router.post("", response_model=InventoryItemRead, status_code=status.HTTP_201_CREATED)
async def add_item(
    payload: InventoryItemCreate, service: InventoryService = Depends(get_service)
) -> InventoryItemRead:
    item = await service.add_item(payload)
    return InventoryItemRead.model_validate(item)


@router.get("", response_model=list[InventoryItemRead])
async def list_items(
    category: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    service: InventoryService = Depends(get_service),
) -> list[InventoryItemRead]:
    items = await service.list_items(category=category, limit=limit, offset=offset)
    return [InventoryItemRead.model_validate(i) for i in items]


@router.get("/low-stock", response_model=list[InventoryItemRead])
async def list_low_stock(
    limit: int = Query(default=100, ge=1, le=500),
    service: InventoryService = Depends(get_service),
) -> list[InventoryItemRead]:
    items = await service.low_stock_items(limit=limit)
    return [InventoryItemRead.model_validate(i) for i in items]


@router.get("/{item_id}", response_model=InventoryItemRead)
async def get_item(
    item_id: uuid.UUID, service: InventoryService = Depends(get_service)
) -> InventoryItemRead:
    try:
        item = await service.get_item(item_id)
    except InventoryError as exc:
        raise _http_error(exc) from exc
    return InventoryItemRead.model_validate(item)


@router.patch("/{item_id}", response_model=InventoryItemRead)
async def update_item(
    item_id: uuid.UUID,
    payload: InventoryItemUpdate,
    service: InventoryService = Depends(get_service),
) -> InventoryItemRead:
    try:
        item = await service.update_item(item_id, payload)
    except InventoryError as exc:
        raise _http_error(exc) from exc
    return InventoryItemRead.model_validate(item)


@router.post("/{item_id}/adjust", response_model=InventoryItemRead)
async def adjust_quantity(
    item_id: uuid.UUID,
    payload: QuantityDelta,
    service: InventoryService = Depends(get_service),
) -> InventoryItemRead:
    try:
        item = await service.adjust_quantity(item_id, payload.delta)
    except InventoryError as exc:
        raise _http_error(exc) from exc
    return InventoryItemRead.model_validate(item)


@router.post("/{item_id}/consume", response_model=InventoryItemRead)
async def consume_item(
    item_id: uuid.UUID,
    payload: QuantityAmount,
    service: InventoryService = Depends(get_service),
) -> InventoryItemRead:
    try:
        item = await service.consume_item(item_id, payload.quantity)
    except InventoryError as exc:
        raise _http_error(exc) from exc
    return InventoryItemRead.model_validate(item)


@router.post("/{item_id}/restock", response_model=InventoryItemRead)
async def restock_item(
    item_id: uuid.UUID,
    payload: QuantityAmount,
    service: InventoryService = Depends(get_service),
) -> InventoryItemRead:
    try:
        item = await service.restock_item(item_id, payload.quantity)
    except InventoryError as exc:
        raise _http_error(exc) from exc
    return InventoryItemRead.model_validate(item)


@router.put("/{item_id}/quantity", response_model=InventoryItemRead)
async def set_quantity(
    item_id: uuid.UUID,
    payload: SetQuantity,
    service: InventoryService = Depends(get_service),
) -> InventoryItemRead:
    try:
        item = await service.set_quantity(item_id, payload.quantity)
    except InventoryError as exc:
        raise _http_error(exc) from exc
    return InventoryItemRead.model_validate(item)


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_item(
    item_id: uuid.UUID, service: InventoryService = Depends(get_service)
) -> Response:
    try:
        await service.delete_item(item_id)
    except InventoryError as exc:
        raise _http_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
