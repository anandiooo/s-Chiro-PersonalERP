"""Application configuration (Phase 0).

Environment-based settings via pydantic-settings. Secrets come from the
environment / ``.env`` -- never hardcoded, never committed (see ``.env.example``).

Both the async (asyncpg) and sync (Alembic) database URLs are derived from the
same Postgres settings so there is a single source of truth.

Spec reference: sections 10, 18, 25.
"""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "test", "production"]


class Settings(BaseSettings):
    """Strongly-typed application settings loaded from the environment."""

    model_config = SettingsConfigDict(
        env_prefix="CHIRO_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- Application ----
    env: Environment = "development"
    debug: bool = False
    log_level: str = "INFO"

    # ---- Database ----
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str = "chiro"
    postgres_password: str = Field(default="chiro_dev_password", repr=False)
    postgres_db: str = "chiro"

    # ---- Agent policy ----
    # Highest permission an HTTP/Telegram caller may request. "execute" keeps
    # self-service channels away from destructive (AUTONOMOUS) actions (spec 13).
    agent_max_permission: str = "execute"
    # Unusually large financial writes are never executed on a caller's blanket
    # approval: they are held for an explicit confirmation even when the request
    # arrived pre-approved (spec section 35, Example 5). Denominated in the
    # account currency; set to 0 (or less) to switch the policy off.
    agent_large_write_threshold: Decimal = Decimal("10000000")

    # ---- Memory (Phase 5) ----
    # When enabled, the agent stores and retrieves contextual memory. The vector
    # width is fixed by infrastructure.memory.embeddings.MEMORY_VECTOR_DIM so the
    # embedder and the pgvector column can never drift apart.
    memory_enabled: bool = False
    # Whether memory uses a NATIVE pgvector column (vector(64) + HNSW index, with
    # similarity computed in SQL). Requires the `vector` server extension.
    #
    # Default false keeps the ERP schema installable on any PostgreSQL: the
    # embedding is stored as JSONB and similarity is computed in Python by
    # infrastructure.memory.store (correct, just unindexed). Turning this on is a
    # schema change, so it also gates migrations 0001 and 0006 -- flip it BEFORE
    # the first `alembic upgrade head`, not after.
    memory_pgvector: bool = False

    # ---- Telegram / OpenClaw (Phase 4) ----
    telegram_enabled: bool = False
    telegram_bot_token: str = Field(default="", repr=False)
    # Comma-separated chat ids. EMPTY MEANS DENY EVERYONE (fail closed).
    telegram_allowed_chat_ids: str = ""
    telegram_webhook_secret: str = Field(default="", repr=False)
    # Capability granted to messages arriving over Telegram.
    telegram_default_permission: str = "execute"
    # When true, a state-changing action is held and the user confirms with "ya".
    # When false, the user's own message counts as authorisation for routine
    # actions (the level cap still applies, so AUTONOMOUS tools stay out of reach).
    telegram_require_approval: bool = True

    # ---- Automation / scheduler (Phase 6) ----
    scheduler_enabled: bool = False
    scheduler_daily_priorities_hour: int = 7
    scheduler_weekly_review_weekday: int = 6  # 0=Monday .. 6=Sunday

    # ---- External integrations (Phase 7) ----
    # Every integration is off by default and its client refuses to construct
    # without the credentials it needs, so a half-configured integration fails
    # loudly at the boundary instead of silently doing nothing (spec 22, 25).
    github_enabled: bool = False
    github_token: str = Field(default="", repr=False)
    github_repository: str = ""  # "owner/name"
    github_base_url: str = "https://api.github.com"

    notion_enabled: bool = False
    notion_token: str = Field(default="", repr=False)
    notion_database_id: str = ""  # the database entries are appended to
    # A Notion database's title column is named by whoever created it, and the API
    # requires the exact name, so it is configuration rather than a guess.
    notion_title_property: str = "Name"
    notion_api_version: str = "2022-06-28"
    notion_base_url: str = "https://api.notion.com/v1"

    calendar_enabled: bool = False
    calendar_id: str = "primary"
    # OAuth2 refresh-token credentials. A Google access token expires within the
    # hour, so the client exchanges the refresh token rather than holding a dead
    # bearer token that worked once during setup.
    calendar_client_id: str = ""
    calendar_client_secret: str = Field(default="", repr=False)
    calendar_refresh_token: str = Field(default="", repr=False)
    calendar_base_url: str = "https://www.googleapis.com/calendar/v3"
    calendar_token_url: str = "https://oauth2.googleapis.com/token"

    # Provider names: "none" (agent runs without an LLM), "mock" (deterministic,
    # for tests/dev), "openai_compat" (any OpenAI-compatible HTTP API: OpenAI,
    # Groq, OpenRouter, Together, a local Ollama/LM Studio server...).
    llm_provider: str = "none"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = ""  # cheap/default tier
    llm_model_strong: str = ""  # used for complex reasoning when set
    llm_api_key: str = Field(default="", repr=False)
    llm_timeout_seconds: float = 30.0
    llm_max_output_tokens: int = 1024

    # ``repr=False`` because the URL embeds the password, and settings are logged
    # at startup -- a credential must not ride into the log file (spec 25).
    @computed_field(repr=False)  # type: ignore[prop-decorator]
    @property
    def database_url(self) -> str:
        """Async SQLAlchemy URL (asyncpg driver).

        Used by both the application and the async Alembic ``env.py``.
        """
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached ``Settings`` instance (single source of truth)."""
    return Settings()
