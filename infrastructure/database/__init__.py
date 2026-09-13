"""Database infrastructure (Phase 0, WORKING).

Async SQLAlchemy engine + session factory over asyncpg, and the FastAPI
``get_session`` dependency. Migrations are managed by Alembic (see ``migrations/``).

Spec reference: section 18.
"""
