"""Async Alembic environment for CHIRO.

Uses the async engine (asyncpg) with the DB URL injected from
``core.config.Settings`` -- no secrets in ``alembic.ini``.

All domain models are imported here so ``Base.metadata`` is fully populated for
autogenerate.

Spec reference: section 18.
"""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context

# ---- Import model modules so their tables register on Base.metadata ----
# (Add new domain model modules here as they are implemented.)
from core import audit as _audit_models  # noqa: F401,E402
from core.config import get_settings
from core.db_base import Base
from domains.assets import models as _assets_models  # noqa: F401,E402
from domains.documents import models as _documents_models  # noqa: F401,E402
from domains.education import models as _education_models  # noqa: F401,E402
from domains.finance import models as _finance_models  # noqa: F401,E402
from domains.inventory import models as _inventory_models  # noqa: F401,E402
from domains.projects import models as _projects_models  # noqa: F401,E402
from domains.tasks import models as _tasks_models  # noqa: F401,E402
from infrastructure.memory import models as _memory_models  # noqa: F401,E402
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config
from sqlalchemy.pool import NullPool

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Inject the async DB URL from settings.
config.set_main_option("sqlalchemy.url", get_settings().database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (emit SQL, no DB connection)."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    """Run migrations in 'online' mode using an async engine."""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(_do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
