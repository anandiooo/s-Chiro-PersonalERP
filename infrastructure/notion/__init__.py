"""Notion integration adapter (Phase 7).

Transport and translation only. Nothing here knows about the database, and no ERP
business logic lives in it (spec 22): a task goes in, a page comes out.
"""

from infrastructure.notion.adapter import NotionAdapter
from infrastructure.notion.client import NotionClient, NotionError, PageRef
from infrastructure.notion.router import router as notion_router

__all__ = [
    "NotionAdapter",
    "NotionClient",
    "NotionError",
    "PageRef",
    "notion_router",
]
