# Development

## Environment

```bash
conda env create -f environment.yml
conda activate chiro
# after changing environment.yml:
conda env update -f environment.yml --prune
```

Run tooling through conda if you prefer not to activate:

```bash
conda run -n chiro pytest -q
```

Python 3.12. Runtime and dev dependencies are pinned in `environment.yml`;
`pyproject.toml` holds tool configuration only.

## Everyday commands

Run tooling through the environment's Python (`python -m <tool>`) rather than the
bare scripts: `conda run` does not reliably place the env's `Scripts` directory
first, so a bare `alembic` can resolve to a different environment's version.

| Task | Command |
|------|---------|
| Activate | `conda activate chiro` |
| Tests | `python -m pytest -q` |
| Lint | `python -m ruff check .` (add `--fix` to auto-fix) |
| Format | `python -m ruff format .` |
| Types | `python -m mypy .` |
| All of the above | `./scripts/check.sh` |
| Migrations | `./scripts/migrate.sh` |
| Run the API | `./scripts/run.sh` |
| Demo data | `python scripts/seed_demo.py` |

Without activating, prefix with `conda run -n chiro`. The `scripts/*.sh` helpers
already do this for you.

## Tests

The suite runs on in-memory SQLite (via `aiosqlite`) and never touches the network
or a paid API:

- `tests/conftest.py` provides `db_session` (fresh schema per test) and `client`
  (FastAPI `AsyncClient` with `get_session` overridden to that session).
- The LLM is replaced by `agent/llm/mock.py::MockLLMProvider`.

| File | Covers |
|------|--------|
| `test_core_config_logging.py`, `test_db_base.py` | core primitives |
| `test_finance_*.py`, `test_finance_extras.py` | finance service, API and tools |
| `test_projects.py`, `test_projects_api.py` | projects |
| `test_tasks.py`, `test_tasks_api.py` | tasks, dependencies, deadlines |
| `test_education.py`, `test_assets.py`, `test_inventory.py`, `test_documents.py` | Phase 2 domains |
| `test_agent_planner.py` | intent, extraction, planning (pure functions) |
| `test_agent_graph.py` | the full pipeline, permissions, verification, HTTP |
| `test_agent_record_grade.py` | grade recording: extraction, component resolution, clarification |
| `test_approvals.py` | confirmation parsing + the pending-approval store |
| `test_memory.py` | embeddings, store, selective retrieval, **both pgvector modes** |
| `test_telegram.py` | parsing, access control, the two-turn approval flow |
| `test_automation.py` | scheduler mechanics and each job |
| `test_integrations.py` | GitHub / Notion / Calendar via a recording transport |
| `test_skeleton_imports.py` | every package imports |

413 tests, no network and no API keys required.

`test_integrations.py` is worth a note: no test in it touches the network, yet it
asserts on the exact bytes that would have been sent — the OAuth2 token body, the
Notion title column, whether the access token was reused. Each client takes an
injectable `httpx` transport, so the assertions are about the real code path rather
than a mocked-out client.

### Caveat: SQLite is not PostgreSQL

Tests exercise the portable paths. PostgreSQL-specific behaviour — real `JSONB`,
`NUMERIC` scale enforcement, enum types, pgvector's native cosine search — is only
exercised against a live database. Run this when you can:

```bash
docker compose up -d db
python -m alembic upgrade head
python -m alembic revision --autogenerate -m "verify"   # the diff should be empty
```

An empty autogenerate diff is the signal that the models and migrations agree.

A real uvicorn server has been started and probed (`/health`, `/openapi.json` →
54 paths), but **the migration chain has not yet been executed against a live
PostgreSQL** — the local server exists, its credentials do not. Until that runs, a
server-level type or constraint mismatch stays invisible.

If you have no Docker, any PostgreSQL 14+ works: point `CHIRO_POSTGRES_*` at it and
skip the compose step. Leave `CHIRO_MEMORY_PGVECTOR=false` unless the `vector`
extension is actually installed.

## Conventions

- `from __future__ import annotations` and full type hints everywhere; `mypy` runs
  with `disallow_untyped_defs`.
- Line length 100, ruff rules `E,F,I,UP,B,C4,SIM`.
- Docstrings say *why*, not *what* — especially where a decision was not obvious.
- Money is always `Decimal`, never float; serialize it as `str`.
- New `Enum` columns must pass `values_callable=enum_values` from `core/db_base.py`.
- Services own business rules; routers and tools stay thin.
- Every state-changing service method audits and verifies.

## Adding a domain

1. `domains/<name>/{models,schemas,repository,service,router}.py`, copying the
   shape of an existing slice (finance is the reference; tasks shows dependencies).
2. A migration with `down_revision` pointing at the current head.
3. Import the models in `migrations/env.py` and `tests/conftest.py` so
   `Base.metadata` is complete.
4. Include the router in `apps/api/main.py`.
5. Tools in `agent/tools/<name>/tools.py`, registered in
   `agent/tools/registry.py`.
6. Formatter branches in `apps/agent/prompts/formatting.py` for readable replies.
7. A planner branch if a new intent routes to it.
8. Tests: service, API, tools. Update `docs/`.

## Gotchas

- **Always use `python -m <tool>`.** `conda run` does not reliably put the
  environment's `Scripts` directory first, so a bare `ruff` / `alembic` / `mypy`
  can resolve to the *base* environment's version. That is not cosmetic: the base
  ruff (0.15.x) sorts imports differently from the pinned 0.8.6 and will rewrite
  files the project's own ruff then rejects.
- **Enum values, not names.** See `docs/database.md`; forgetting
  `values_callable` breaks only on a real PostgreSQL server.
- **`Mapped[...]` typing.** Use `Mapped[Decimal | None]`, `Mapped[date | None]`,
  etc. — not `Mapped[object]`.
- **Session ownership.** Services operate inside the caller's transaction; they
  flush but never commit. `get_session` commits on success and rolls back on error.
- **Renaming a tool** breaks the planner's string references. Keep tool names in
  one place: the registry.
- **Never share a `Column` object between `create_table` calls** in a migration —
  a `Column` is stateful and the second use raises
  `ArgumentError: Column object ... is already assigned to Table`. Build fresh
  columns per table (see `migrations/versions/0003_projects_tasks.py`).
- **`CHIRO_MEMORY_PGVECTOR` is a schema switch, not a runtime toggle.** It is read
  by the ORM *and* by migrations `0001`/`0006`, so set it before the first
  `alembic upgrade head`. Changing it later needs a new revision — Alembic will not
  re-run `0001`/`0006`, and the column type would no longer match the models.
- **Reusing a `Column` across `MetaData` objects** breaks the same way in tests.
  Build a fresh `Table` per assertion instead of hoisting the column.
