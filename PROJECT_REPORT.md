# CHIRO — Project Report

**Date:** 2026-09-13
**Scope:** status of the implementation against `FULLSPEC.md`, with verification evidence.
**Companion documents:** `README.md` (quickstart), `TASK.md` (living checklist), `docs/` (design detail).

> This is a point-in-time snapshot. `TASK.md` is the document that stays current.

---

## 1. Headline

The backend is implemented through **Phase 7** and verified green: tests, lint, types
and the migration chain all pass with the project's pinned tooling. A **real
uvicorn server** has now been started and probed, which closes the "the server
binary was never run" gap.

Two things are NOT done, and both are risks rather than features:

1. **The schema has never been applied to a real PostgreSQL.** Migration SQL
   compiles and is now generated correctly in both storage modes; it has not
   executed against a server.
2. **The container image has never been built** — Docker is not installed on the
   development machine.

The working tree is now committed, so the earlier "nothing is under version control"
risk is closed. CI is written but has never run — there is no remote yet.

---

## 2. Verification evidence

All commands below were run from the repository root on 2026-09-13.

| Check | Command | Result |
|-------|---------|--------|
| Tests | `python -m pytest -q` | **413 passed** (~20 s) |
| Lint | `python -m ruff check .` | All checks passed (ruff 0.8.6) |
| Types | `python -m mypy .` | Success — 166 source files, no issues |
| Migrations | `python -m alembic upgrade head --sql` | `0001` → `0008`, correct in **both** pgvector modes |
| App wiring | `tests/test_app_smoke.py` | 54 paths registered, `/health` → 200 with lifespan |
| **Real server** | uvicorn, then `/health` + `/openapi.json` | starts, 54 paths, `/health` → `200 {"status":"degraded"}` |

The suite needs no network, no API keys and no database (in-memory SQLite; the LLM
is mocked). `./scripts/check.sh` runs all of it.

The real-server row is new: a uvicorn server was started, ran its lifespan, emitted
structured JSON logs with correlation IDs, and served the OpenAPI document. With
the database unreachable it reports `{"status":"degraded","database":"unavailable"}`
— the honest failure path, not a crash.

### Scale

| Metric | Count |
|--------|-------|
| Python files | ~174 (166 type-checked; `migrations/versions` excluded from mypy) |
| ERP domains | 7 — finance, projects, tasks, education, assets, inventory, documents |
| Agent tools | 41 |
| HTTP paths | 54 (82 operations) |
| Alembic revisions | 8 |
| Test modules | 27 |
| Tests | 413 |
| Git commits | 4 |

---

## 3. What is built

| Phase | Status | Notes |
|-------|--------|-------|
| 0 — Foundation | ✅ | config, structured logging + correlation IDs, audit table, async engine, Alembic, Docker, CI |
| 1 — ERP core | ✅ | Finance (accounts, transactions, transfers, summaries, spending anomalies), Projects (milestones, derived progress), Tasks (dependencies with cycle detection, overdue/upcoming) |
| 2 — Remaining domains | ✅ | Education (courses, assignments, exams, deterministic grade projection), Assets, Inventory, Documents (metadata + file reference only) |
| 3 — Agent core | ✅ | deterministic intent classification, entity extraction, planning, 41 tools, permissions, post-write verification, LLM-phrased responses |
| 4 — Telegram / OpenClaw | ✅ | allow-list that fails closed, webhook secret, two-turn approval flow |
| 5 — Memory | ✅ | pgvector store, selective top-k retrieval, hashing embeddings |
| 6 — Automation | ✅ | interval scheduler, 4 jobs (daily priorities, deadline reminders, spending anomalies, weekly review) |
| 7 — Integrations | ✅ | GitHub, Notion and Google Calendar; client/adapter/router each, injected transports, off by default and credential-gated |
| 8 — Production | ⬜ | documented in `docs/deployment.md`; nothing applied to a VPS |
| Frontend (Next.js) | ⬜ | out of scope for this pass (backend-only) |

### Architecture in one paragraph

A modular monolith. `apps/api` and `apps/agent` sit on top of thin domain routers,
which delegate to services; services own every business rule and are the only
callers of repositories; repositories are the only SQL surface. The agent never
touches SQL or repositories — it goes through registered tools, which call
services. Deterministic work (intent, extraction, planning, arithmetic, anomaly
detection) happens in code; the LLM is used to phrase answers and to classify only
when no rule matches. Every state-changing service method audits its action and
re-reads the row to verify it landed.

---

## 4. Deliberate deviations from the spec

| Deviation | Rationale |
|-----------|-----------|
| **LangGraph is not a dependency** (spec §4 lists it) | The pipeline is an explicit runner whose nodes are `async (state, ctx) -> state` — exactly the `StateGraph` node contract. Dropping them into LangGraph later needs no node changes. It works today with no extra dependency and is fully testable without a model. Documented at the decision point in `apps/agent/graph.py`. |
| **Hashing embedder instead of a model** (spec §11) | Downloading an embedding model conflicts with "keep local development lightweight" (spec §28). The `Embedder` interface makes a real provider a drop-in change. |
| **Approval is a two-turn exchange on chat** (spec §13 vs §33) | §13 requires approval for EXECUTE actions; §33's MVP shows a single message creating a transaction. Resolved by making the policy explicit and configurable: `CHIRO_TELEGRAM_REQUIRE_APPROVAL` (default true → hold, ask, run on "ya"). The granted level cap still blocks AUTONOMOUS tools either way. |
| **No Redis / broker** (spec §23, RULE 11) | The scheduler is an in-process asyncio loop with a documented single-instance constraint. Same trade-off for the in-process approval store. |
| **pgvector is optional, not required** (spec §11 names it) | Migration `0001` originally ran `CREATE EXTENSION vector` unconditionally, which made the *entire ERP schema* uninstallable on any PostgreSQL without pgvector — even with memory switched off. `CHIRO_MEMORY_PGVECTOR` now selects a native `vector(64)` + HNSW column or a portable `JSONB` one, read by both the ORM and the migrations so they cannot disagree. The native path is still there, and is the intended production setting. |

---

## 5. Known gaps

**Blocking real confidence**

- Applied to a live PostgreSQL: `docker compose up -d db && python -m alembic upgrade head`,
  then `python -m alembic revision --autogenerate` should produce an empty diff.
  Until then, a server-level type or constraint mismatch stays invisible. This is
  blocked locally, not untested by choice — see §6.
- The end-to-end MVP flow has not been walked against a live database (create an
  account, then `POST /api/v1/agent/message` and read the transaction back). The
  pipeline is covered by `test_agent_graph.py` over SQLite; the live path is not.
- pgvector's native cosine search is unexercised — tests take the portable
  in-Python fallback on SQLite, and no local PostgreSQL has the `vector`
  extension installed. The migration SQL for the native mode is verified
  (`--sql` output), the query itself is not.

**Feature gaps (documented in `TASK.md`)**

- OpenTelemetry not started.
- CI (`.github/workflows/ci.yml`) is written but has never run — there is no remote.
- Frontend not started.

**Closed since the earlier draft of this report**

- Idempotency keys for financial writes (spec §16).
- Size-based confirmation policy for unusually large writes (spec §35 example 5):
  `CHIRO_AGENT_LARGE_WRITE_THRESHOLD` holds the write for explicit confirmation even
  when the request arrived pre-approved.
- `education.record_grade` is now reachable from the planner. The obstacle was not
  intent matching but *reference* resolution: a component title contains digits
  ("Tugas 1"), so a bare number in "catat nilai Tugas 1" is not a score. The planner
  resolves the component first, strips its title and course code from the text, and
  only then reads a number out of the remainder — and it still clarifies rather than
  guesses when the component cannot be pinned down.
- GitHub, Notion and Google Calendar integrations (§22). All three follow the
  Telegram adapter shape (client / adapter / router), take an injectable HTTP
  transport so the tests assert on the exact request instead of mocking the client,
  and fail closed: `404` when disabled, `503` when enabled without credentials,
  `502` on an upstream failure.

---

## 6. Risks and environment hazards

### Version control (was the highest risk, now closed)

`git log` reported no commits when this report was first written, with every file
untracked. The tree is now committed. What remains is that no remote exists, so CI
has never run and there is no off-machine backup.

### What blocks live verification on this machine

The gap in §5 is not a decision to skip the database — the machine cannot currently
reach one. What was found:

- **Docker is not installed.** `docker compose up -d db` — the documented path —
  cannot run. The check is worth stating precisely, because it is easy to get wrong:
  `docker` is not resolvable, no `docker` service is registered, and
  `C:\Program Files\Docker` is an *empty* directory. What remains is a stale
  `C:\Program Files\Docker\Docker\resources\bin` entry on `PATH` and orphaned
  install logs in `C:\ProgramData\DockerDesktop` — the residue of a Docker Desktop
  install that was removed. Seeing "Docker" on `PATH` is not evidence of Docker.
- **PostgreSQL 18.4 *is* running** on `127.0.0.1:5432, but without pgvector:
  `pg_available_extensions` lists 254 extensions and `vector` is not among them.
- **The shell is not elevated** (`administrator: False`), so nothing can be
  written into `C:\Program Files\PostgreSQL\18` to install it.
- **Credentials are unknown.** `pg_hba.conf` requires `scram-sha-256` for all local
  connections; the `chiro` role exists but its password is not recorded anywhere in
  the project, and neither is the `postgres` superuser's.
- **`.env` has not been created.** It was deliberately left for the owner to write,
  so no password ever entered this session's transcript. That is the right default,
  but it means the live-database step is waiting on a human, not on code.

**Consequence for the pgvector work in §4 and §7:** the "make it optional" change
was made *because* of these findings, but it is not a workaround for this machine
alone — an unconditional `CREATE EXTENSION vector` would have blocked the schema on
any PostgreSQL without the extension, which is the common case. The local machine
is what surfaced it.

### `conda run` picks the wrong binaries

`conda run -n chiro <tool>` does not reliably put the environment's `Scripts`
directory first on this machine. Two observed failures:

- `conda run -n chiro alembic` resolves to the **base** environment's Alembic
  (1.18.5, not the project's 1.14.0) and dies with a misleading
  `ModuleNotFoundError: pythonjsonlogger`, because the base interpreter lacks the
  project's dependencies;
- `conda run -n chiro ruff` resolves to the base env's ruff (0.15.21), whose import
  grouping differs from the pinned 0.8.6 — it rewrote 26 files into a layout the
  project's own ruff then rejected (29 × I001).

Every script and doc now invokes tools as `python -m <tool>`, which pins both the
interpreter and the version.

### IDE

Pylance reports `Import "sqlalchemy.ext.asyncio" could not be resolved` across the
project. That is VS Code using the wrong interpreter — select the `chiro` conda
environment. Not a code defect.

---

## 7. Defects found and fixed during validation

The first full run after implementation had **17 failures**. They are recorded
because they show where the risk actually was — in integration, not in the
individual pieces.

| # | Defect | Fix |
|---|--------|-----|
| 1 | `Intent.LIST_TRANSACTIONS` referenced by the planner but never defined on the enum — every plan raised `AttributeError` | added the enum member and its keyword rule |
| 2 | Derived progress at 100% did not complete the project, while an explicit update did | one shared `_apply_progress` rule used by both paths |
| 3 | `GET /api/v1/tasks` returned all tasks; the agent tool returned only open ones | API now defaults to open-only, so there is one behaviour |
| 4 | **Telegram writes could never happen** — the adapter held EXECUTE actions for approval and nothing could approve them | implemented approval resumption (`apps/agent/approvals.py`): held per conversation, run on an unambiguous "ya", consumed once, never cross-conversation |
| 5 | Three incorrect test assumptions (not code bugs) | single graded component leaves nothing to project; a 4-unit item above a minimum of 2 is not low stock; `session.get` needs a `UUID`, not a string |
| 6 | **Migrations `0003`–`0005` shared `Column` objects across `create_table` calls** — a `Column` is stateful, so the first `alembic upgrade head` would have raised `ArgumentError: Column ... already assigned to Table` | each table now builds fresh columns via helper functions; proven by offline SQL generation |
| 7 | Pre-existing lint/type debt: E501 in migration `0002`, untyped test helpers, `str`+`Enum`, `Generic[T]` | modernized (`StrEnum`, PEP 695) — ruff and mypy are clean for the first time |

Also fixed during review, before any of this ran: SQLAlchemy persisting enum
*names* while the migrations declared enum *values* (every write would fail against
real PostgreSQL), audit payloads containing non-JSON-safe `Decimal`/`date` values,
a session used after its `async with` block closed, and a delete-verification path
that could read the SQLAlchemy identity map instead of the database.

### Found during the live-run validation pass

These two are not from that first test run — they were found while trying to get
the backend actually running, and neither would have been caught by the suite.

| # | Defect | Fix |
|---|--------|-----|
| 1 | **Migration `0001` ran `CREATE EXTENSION vector` unconditionally.** Because Alembic runs `0001` before anything else, the *whole ERP schema* — finance, tasks, every table — could not be installed on a PostgreSQL without pgvector, even with memory disabled. The extension is only needed for the `memories.embedding` column. | `CHIRO_MEMORY_PGVECTOR` (default `false`) now gates migrations `0001` and `0006` as well as the ORM, so the schema installs anywhere. The native `vector(64)` + HNSW path is unchanged when the flag is on. |
| 2 | **The image would have failed at startup.** `Dockerfile` ran uvicorn through `conda run`, which needs write access to conda's own root-owned directories; the image drops to a non-root user (`uid 10001`), so the container's `CMD` would have failed on the first production-style run. Nothing in the test suite builds or runs an image, which is why it survived to this point. | Bake the environment's `bin` onto `PATH` and call `python -m uvicorn` directly. |

Defect 1 is the more interesting one: it was reachable *only* by trying to install
against a real server, which is exactly the gap §5 describes. It also explains the
`--sql` row in §2 — the fix turned one schema into two (native vector, or plain
JSONB), so the offline check now has to compile both, and it does.

---

## 8. Recommended next steps

1. **Commit.** In logical chunks: foundation → domains → agent → channels → docs.
   This is first for a reason: the working tree is currently the only copy of ~158
   files, and every step below modifies it.
2. **Prove the schema against a real database.** Either install Docker, or point
   `CHIRO_POSTGRES_*` at the PostgreSQL 18.4 instance already running locally
   (write `.env` first). Then `python -m alembic upgrade head`, followed by a
   scratch `python -m alembic revision --autogenerate -m "verify"` — the diff
   should be empty. Leave `CHIRO_MEMORY_PGVECTOR=false` unless the `vector`
   extension is actually installed; see §6 for why that server has neither.
3. **Run the app for real and walk the MVP flow** (`./scripts/run.sh`, `curl /health`
   — already done and green — then create an account and
   `POST /api/v1/agent/message {"message": "Catat makan 35 ribu.", "permission_level": "execute", "approved": true}`,
   and read the transaction back). This is the one part of §5 that only a live
   database can close.
4. Then the feature gaps in priority order: financial-write idempotency keys →
   large-write confirmation policy → one real integration (GitHub or Calendar) →
   frontend dashboard.
