"""Shared Pydantic schema primitives (Phase 0).

``BaseSchema`` configures ORM-mode (``from_attributes``) so schemas can be
built directly from ORM instances.

Spec reference: sections 17, 38.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class BaseSchema(BaseModel):
    """Base for all API/response schemas."""

    model_config = ConfigDict(from_attributes=True)
