# CHIRO — Implementation Status & Remaining Work

Personal Enterprise Operating System (Personal ERP + AI Agent).
Living checklist of what is **done** vs. **not done**, mapped to the phases in `FULLSPEC.md`.

- **Environment:** miniconda env `chiro` (Python 3.12), deps in `environment.yml`.
- **Run tooling via:** `python -m <tool>` inside the env (`conda activate chiro`),
  or `conda run -n chiro python -m <tool>`. Do **not** call bare scripts through
  `conda run` — see "Environment hazards" below for why.
- **Config env prefix:** `CHIRO_` (see `.env.example`).
- **Quality gate:** `./scripts/check.sh` (ruff → mypy → pytest).

Legend: ✅ done · 🟡 partial/scaffold · ⬜ not started · 🔒 blocked · ⚠️ see notes

---

## ✅ Verification status of this pass

**Ran and green** (all with the project's own pinned tools):

```bash
python -m pytest -q                    # 413 passed in ~20s
python -m ruff check .                 # All checks passed  (ruff 0.8.6)
python -m mypy .                       # Success: no issues found in 166 files
python -m alembic upgrade head --sql   # 0001 -> 0008, in BOTH pgvector modes
```

A **real uvicorn server** has also been started (Phase 0's acceptance criterion):
it ran its lifespan, emitted structured JSON logs with correlation IDs, registered
the versioned routers, and answered `GET /health` → `200 {"status":"degraded"}`
with `database: "unavailable"` — the honest degradation path when the DB is
unreachable, not a crash. `/openapi.json` served **54 paths**.

The migration check matters: it exercises the whole revision chain and compiles
every DDL statement for PostgreSQL, which caught a real bug (see below).

The suite is 413 tests, covering every domain slice, the agent pipeline end to end,
the approval flow, app wiring (`test_app_smoke.py`), memory, the Telegram channel,
the external integrations, automation, and the deviation list below.

**Not yet run:**

- `python -m alembic upgrade head` against a **live** PostgreSQL, and the
  `alembic revision --autogenerate` "empty diff" check that proves the models and
  migrations agree. The offline SQL is generated but never executed, so a
  constraint/type mismatch with the server would still be invisible. *Blocked on
  local DB credentials — see `.env.example`; the `chiro` role exists but its
  password is unknown, and `pg_hba.conf` is `scram-sha-256` throughout.*
- the pgvector **native** cosine search path (no `vector` extension is installed
  locally; tests take the portable in-Python fallback).

### Local environment findings

- **Docker is not installed** on this machine, so `docker compose up -d db` is
  untested. A local **PostgreSQL 18.4** is running on `127.0.0.1:5432` instead.
  Evidence, because a naive check is misleading here: `docker` is not resolvable,
  no `docker` service is registered, and `C:\Program Files\Docker` is an *empty*
  directory. A stale `C:\Program Files\Docker\Docker\resources\bin` entry is still
  on `PATH` and orphaned install logs remain in `C:\ProgramData\DockerDesktop` —
  the remains of a Docker Desktop installation that was removed.
- That PostgreSQL has **no `vector` extension** (254 extensions, no pgvector),
  which is what motivated making pgvector optional — see below.
- The shell is **not elevated** (`administrator: False`), so nothing can be
  installed into `C:\Program Files\PostgreSQL\18`.
- **`.env` does not exist yet.** It is deliberately left to the owner to write, so
  the database password never passes through a tool call. Until it exists, the
  live-database steps below stay blocked on a human, not on code.

### Defects found and fixed while validating this pass

Writing the code was not the hard part; running it was. The first full run had
**17 failures**, in five distinct groups:

1. `Intent.LIST_TRANSACTIONS` was referenced by the planner but never defined on
   the enum — every plan fell through to it and raised `AttributeError`.
2. Derived progress (all milestones complete) did not mark the project
   `COMPLETED`, while an explicit progress update did. Now one shared rule.
3. `GET /api/v1/tasks` defaulted to *all* tasks while the agent tool defaulted to
   open-only. The API now defaults to open-only too, so there is one behaviour.
4. **Telegram writes could never happen.** The adapter correctly held an EXECUTE
   action for approval — but nothing could ever approve it. Fixed by implementing
   approval resumption (`apps/agent/approvals.py`): the held action is remembered
   per conversation and the next "ya" runs it. `tests/test_approvals.py` covers the
   parsing, the store and the pipeline paths.
5. Three of my own test assumptions were wrong (a single graded component leaves
   nothing to project; a 4-unit item above a min of 2 is not low stock;
   `session.get` needs a `UUID`, not a string).

Two more were caught by reading rather than running:

6. **Migrations `0003`–`0005` shared `Column` objects across `create_table`
   calls.** A `Column` is stateful, so the second use raises
   `ArgumentError: Column object ... is already assigned to Table` — the first
   `alembic upgrade head` would have died. Now each table builds fresh columns via
   helper functions (and the offline SQL generation above proves it).
7. Every schema-modernization and typing issue ruff/mypy flagged, including
   pre-existing ones (E501 in migration `0002`, untyped test helpers, `str`+`Enum`
   → `StrEnum`, `Generic[T]` → PEP 695). Both tools were **not** clean before this
   pass; both are clean now.

### Environment hazards worth knowing

**`conda run` does not put the environment's `Scripts` directory first.** Two
consequences, both hit during this pass:

- `conda run -n chiro alembic` resolves to the **base** environment's Alembic
  (1.18.5), not the project's (1.14.0), and dies with a confusing
  `ModuleNotFoundError: pythonjsonlogger` because the base interpreter lacks the
  project's dependencies;
- `conda run -n chiro ruff` resolves to the base env's ruff (0.15.21), whose isort
  grouping differs from the project's pinned 0.8.6 — it silently rewrote import
  blocks into a layout the project's own ruff then rejected (29 × I001).

Every script and doc now invokes tools as `python -m <tool>`, which pins the
interpreter and the version.

---

## Snapshot

| Area | Status | Notes |
|------|--------|-------|
| Repo bootstrap (git, env, tooling) | ✅ | conda env, ruff/mypy/pytest all green |
| Core (config, logging, audit, enums, DB base) | ✅ | correlation IDs, async engine, shared `json_safe` audit writer |
| Docker Compose + Dockerfile | 🟡 | written; **not built/run** (Docker unavailable in dev shell) |
| Alembic (async) + 8 migrations | 🟡 | `0001`–`0003` verified as offline SQL earlier; `0004`–`0008` not yet |
| FastAPI app + `/health` + 12 routers | 🟡 | all routers exercised via the ASGI test client; uvicorn never started |
| Agent core (state, nodes, graph, registry) | ✅ | deterministic planner + optional LLM, approval resumption |
| Domain agent tools (41 registered) | ✅ | finance, tasks, projects, education, assets, inventory |
| Memory (pgvector optional + selective retrieval) | ✅ | both modes tested; native pgvector path unexercised (no local extension) |
| Telegram / OpenClaw channel | ✅ | allow-list fails closed; webhook secret; two-turn approval |
| Automation / scheduler | ✅ | opt-in; 4 jobs, failure isolation tested |
| Integrations (GitHub / Notion / Calendar) | ✅ | off by default; credential-gated, injected transports |
| README + `docs/` (7 files) + `scripts/` + CI | ✅ | written this pass |
| Frontend (Next.js) | ⬜ | out of scope (backend-only) |
| Live DB verification (migrate + real Postgres) | 🔒 | needs Docker or a reachable Postgres |
| VPS production hardening | ⬜ | documented in `docs/deployment.md`, not applied |

---

## PHASE 0 — Foundation  ✅

### Done
- `git init`, `.gitignore`, `.dockerignore`, `.env.example` (placeholders only).
- `environment.yml` (conda + pip), `pyproject.toml` (ruff/mypy/pytest config only).
- `core/config.py` — `Settings` (pydantic-settings), computed async `database_url`,
  cached `get_settings()`; LLM, agent-policy, memory, Telegram and scheduler settings.
- `core/logging.py` — JSON logs, correlation-ID `ContextVar`.
- `core/db_base.py` — `Base`, mixins, `BaseModel`, **`enum_values`** (see caveats).
- `core/audit.py` — `AuditLog` model, `write_audit`, **`json_safe`** normalization.
- `core/enums.py` — shared `Priority` + deterministic weights.
- `core/schemas.py`, `core/repository.py` — generic schema/repository bases.
- `infrastructure/database/session.py` — engine, session factory, `get_session`.
- `apps/api/main.py` — app factory, correlation-ID middleware, `/health`, routers,
  optional scheduler in the lifespan.
- `tests/conftest.py` — in-memory async SQLite session + FastAPI async client.
- Alembic async `env.py` importing every model module.
- `README.md`, `docs/` (architecture, database, agent, tools, security, deployment,
  development), `scripts/` (run, migrate, check, seed), GitHub Actions CI.

### Not done
- 🔒 Live DB run (`docker compose up` + `alembic upgrade head` + `/health`).

---

## PHASE 1 — ERP Core  ✅

### Finance (reference vertical slice)
- `domains/finance/` — models, schemas, repository, service, router.
  `Account`, `Transaction` (`NUMERIC(18,2)`, `transaction_type`, counterparty for
  transfers), audit + verification-after-write, SQL-side aggregation.
- Tools: `create_expense`, `create_income`, `create_transfer`, `get_balance`,
  `get_monthly_summary`, `get_spending_by_category`, `list_transactions`,
  `detect_spending_anomalies` (deterministic detection, spec §24).
- API: accounts, expense/income/transfer, list, balance, summary,
  spending-by-category, anomalies.
- Tests: `test_finance_service.py`, `test_finance_api.py`, `test_finance_tools.py`,
  `test_finance_extras.py` (income/transfer over HTTP, categories, anomalies, tools).
- ✅ Idempotency keys for financial writes (spec §16).
- ✅ Confirmation policy for unusually large writes (spec Example 5) —
  `CHIRO_AGENT_LARGE_WRITE_THRESHOLD`; the approval gate covers the rest.

### Projects
- `domains/projects/` — `Project` (status, priority, progress 0–100 with CHECK,
  dates), `Milestone`, repository with SQL-side priority ordering.
- Service: create/list/get/update/archive, milestones, progress (explicit or
  **derived** from milestone completion), summary.
- Tools: create/list/get/update/archive project, create_milestone,
  update_project_progress.
- Tests: `test_projects.py`, `test_projects_api.py`.

### Tasks
- `domains/tasks/` — `Task` (title, status, priority, due date, estimate, project,
  tags, completed_at), `TaskDependency` (unique + self-dependency CHECK).
- Service: create/list/get/update/complete/cancel/delete, overdue/upcoming,
  dependency validation including **cycle detection**, blockers.
- Tools: create/list/update/complete/delete/get_overdue/get_upcoming.
- Tests: `test_tasks.py`, `test_tasks_api.py`.

---

## PHASE 2 — Education / Assets / Inventory / Documents  ✅
- **Education** — universities, instructors, courses, assignments, exams; service
  with grading, upcoming deadlines, **deterministic grade projection** (needed
  average on remaining components, with achievable/already-achieved/impossible
  cases reported explicitly); 9 tools; `test_education.py`.
- **Assets** — category, condition, purchase/current value, warranty; SQL-side
  summary and depreciation; 5 tools; `test_assets.py`.
- **Inventory** — quantity never negative (service **and** DB CHECK), consume/
  restock/adjust/set, low-stock in SQL; 5 tools; `test_inventory.py`.
- **Documents** — metadata + `file_ref` only, never binaries; title/excerpt search;
  `test_documents.py`. No agent tool (spec specifies none).

---

## PHASE 3 — Agent Core  ✅
- `agent/llm/` — `LLMProvider` contract, `errors`, `MockLLMProvider`,
  `OpenAICompatProvider` (OpenAI/Groq/OpenRouter/Together/DeepSeek/Ollama/LM Studio),
  `factory`, `routing` (cheap vs strong tier).
- `agent/planner/` — `intent` (deterministic bilingual rules, LLM fallback only when
  nothing matches), `extraction` (money/category/date/duration), `planner`
  (intent + entities → tool calls, clarification instead of guessing).
- `agent/tools/` — `Tool` base (schema + permission enforcement), `registry`
  (41 tools, JSON schemas), `serializers` (compact results).
- `apps/agent/` — `state` (`AgentState`, `ToolCallResult`), `context`
  (`AgentContext`), `nodes/` (understand, retrieve, plan, permissions, execute,
  verify, recover, respond, memory), `graph` (`AgentRunner`), `router`
  (`POST /api/v1/agent/message`), `prompts/` (system prompt + deterministic
  formatters).
- Tests: `test_agent_planner.py` (pure functions), `test_agent_graph.py`
  (end-to-end: the "Catat makan 35 ribu" MVP path, approval gating, read-only
  refusal, clarification, tool-failure honesty, unverified-write detection, LLM
  fallbacks, permission cap over HTTP).

### Notes / deviations
- ⚠️ **LangGraph is not a dependency.** Nodes have the exact
  `async (state, ctx) -> state` shape a LangGraph `StateGraph` node expects, so
  the orchestrator can be swapped without touching them. Rationale and the
  alternative are documented in `apps/agent/graph.py` and `docs/architecture.md`.
- ✅ **`education.record_grade` is reachable from the deterministic planner.**
  `RECORD_GRADE` is a distinct intent, matched only when a recording verb sits next
  to a score word ("catat nilai ..."), so it no longer collides with
  `GRADE_PROJECTION` — `"catat nilai barang"` stays an asset-status utterance.
  The real difficulty was that component titles carry digits: in "catat nilai
  Tugas 1", `1` is part of a title, not a score. The planner resolves the component
  first, strips its title and course code out of the text, and only then looks for
  a bare number in what remains. Nothing is guessed: an unresolvable component
  produces a clarification naming what is on record, and the component's *kind* is
  read off the resolved row rather than the wording.
- ⬜ `agent/evaluator/` is still an empty package: intent/tool-selection/refusal
  evaluations are covered by tests, not by a separate eval harness.

---

## PHASE 4 — Telegram / OpenClaw  ✅
- `infrastructure/telegram/` — `client` (Bot API adapter), `adapter` (update
  parsing, allow-list, agent turn, reply), `router` (`POST /api/v1/telegram/webhook`
  with secret-token check).
- Access control **fails closed**: an empty allow-list denies everyone.
- Chat messages arrive unapproved, so writes surface as pending approvals.
- Tests: `test_telegram.py`.
- ⬜ OpenClaw itself is not installed; the adapter is the integration point, and
  the docs say OpenClaw sits in front of the same contract.

## PHASE 5 — Memory  ✅
- `infrastructure/memory/` — `embeddings` (deterministic `HashingEmbedder` +
  cosine), `models` (`memories`, embedding column chosen by `CHIRO_MEMORY_PGVECTOR`),
  `store` (native pgvector cosine search, portable in-Python fallback), `factory`
  (opt-in).
- Selective retrieval (top-k), memory-type filtering, `memory_update` node storing
  only meaningful turns.
- Tests: `test_memory.py`, including both storage modes.
- **pgvector is optional.** `CHIRO_MEMORY_PGVECTOR` (default `false`) is read by
  *both* the ORM and migrations `0001`/`0006`, so they can never disagree:

  | value | `memories.embedding` | similarity search | needs |
  |---|---|---|---|
  | `false` (default) | `JSONB` | cosine in Python, bounded window | nothing |
  | `true` | `vector(64)` + HNSW index | `<=>` in SQL, index-backed | `vector` extension |

  Before this change migration `0001` ran `CREATE EXTENSION vector`
  unconditionally, so the **entire ERP schema failed to install** on any
  PostgreSQL without pgvector — even with memory switched off. `alembic upgrade
  head --sql` is verified to emit correct SQL in both modes. The
  `alembic revision --autogenerate` "empty diff" check is **not** verified for
  either mode: autogenerate needs a live connection, which this machine does not
  have (see below).
  `SqlMemoryStore` additionally checks the dialect at runtime, so a `pgvector=true`
  store pointed at a `JSONB` column (or at SQLite) silently uses the portable path
  rather than emitting `<=>` against the wrong type.
- ⚠️ `memory_pgvector` is a **schema switch, not a runtime toggle**: set it before
  the first `alembic upgrade head`. Flipping it on an existing database needs a new
  revision — Alembic will not re-run `0001`/`0006`.
- ⚠️ A real embedding model is a drop-in via the `Embedder` interface; the hashing
  embedder exists because downloading models conflicts with spec §28.

## PHASE 6 — Automation  ✅
- `infrastructure/automation/` — `scheduler` (interval loop, job failure isolation),
  `jobs` (daily priorities, deadline reminders, spending anomalies, weekly review),
  `notifier` (Log/Chat/Recording).
- Wired into the app lifespan, disabled by default; docs say to enable on exactly
  one instance.
- Tests: `test_automation.py`.

## PHASE 7 — Integrations  ✅
- `infrastructure/{github,notion,calendar}/` — each has the same three pieces as
  the Telegram worked example: a `client` (transport, credentials, typed errors), an
  `adapter` (Chiro concepts → the vendor's payload) and a `router`
  (`/api/v1/integrations/<name>`).
- **Every client takes an injectable `httpx` transport**, which is what makes the
  suite honest: `tests/test_integrations.py` asserts on the *exact request that
  would have gone out* — the title column, the OAuth2 form body, whether the access
  token was reused instead of re-fetched. No test touches the network.
- **All three fail closed.** Disabled → `404`; enabled without credentials → `503`
  from a client that refuses to construct. Upstream failures are `502` (the vendor's
  outage is not Chiro's), an unknown task is `404` *before* anything is sent.
- `infrastructure/http.py` — one `request_json` helper: raises the caller's typed
  error on a transport failure or an unexpected status, reports status + a body
  snippet, never headers, and returns `None` for the empty `204` body.
- Repositories gained `list_with_course` (assignments and exams joined to their
  course) so the planner can resolve a grade component without N+1 queries.
- Credentials are `repr=False` throughout, so a token cannot ride into a traceback
  or the startup log — `test_secrets_are_kept_out_of_the_settings_repr` guards it.

Spec note: §22 says *"do not implement all of these immediately"*. All three were
requested explicitly; the cost is contained because each is off by default and
carries no runtime dependency (no scheduler job, no startup call).

## PHASE 8 — Production  ⬜
- Documented in `docs/deployment.md` (Docker, HTTPS via Caddy, UFW, backups,
  migration strategy, restart policies, "scheduler on one instance").
- Nothing has been applied to a real VPS.

---

## Cross-cutting remaining
- ⬜ Frontend (Next.js dashboard) — deferred; backend-only pass.
- ⬜ OpenTelemetry (structured logging + correlation IDs are in place).
- ⚠️ `.github/workflows/ci.yml` exists (ruff → mypy → pytest → offline migration
  chain) but has **never run**: there is no remote, so nothing has pushed to it.
  Note it invokes tools bare (`ruff check .`), not as `python -m ruff` — correct
  inside a clean CI venv, but worth knowing when reproducing a CI failure locally.
- ⬜ A Postgres-backed integration test run (SQLite covers the portable paths only).
- ⬜ `agent/evaluator/` is still an empty package (see Phase 3 notes).

**Closed since the previous pass:**
- ✅ Idempotency keys for financial writes (spec §16) — commit `Add idempotency keys
  and a large-write confirmation policy`.
- ✅ Large-write confirmation policy (spec Example 5) — same commit;
  `CHIRO_AGENT_LARGE_WRITE_THRESHOLD` holds a write for explicit confirmation even
  when the request arrived pre-approved.
- ✅ `education.record_grade` routing (see Phase 3 notes).

---

## Known caveats / gotchas found while building

1. **Enum values, not names.** SQLAlchemy persists enum member *names* by default,
   while the migrations declare PostgreSQL enums with member *values*. Without
   `values_callable=enum_values` (`core/db_base.py`), every write would fail with
   `invalid input value for enum` against a real server. Now applied to every enum
   column.
2. **Audit payloads are normalized.** Services pass `Decimal`, `date`, enum and
   UUID values into audit arguments/results; `write_audit` runs them through
   `core.audit.json_safe` so the JSON column never chokes on them.
3. **`TaskDependency` self-reference** is prevented by a CHECK constraint *and* the
   service; cycles are detected by walking the graph up from the new edge.
4. **A clarification or approval turn makes no LLM call** — a deliberate cost
   decision, easy to regress.
5. **Timestamps are not compared for equality** after a write (dialect round-trip
   differences); presence is checked instead (`expect_set` in the education
   service).

---

## Immediate next steps (recommended order)

1. **Unblock the DB.** Docker is not installed here, so the documented
   `docker compose up -d db` path cannot run on this machine. Either install Docker,
   or write `.env` and point `CHIRO_POSTGRES_*` at the PostgreSQL 18.4 instance
   already running on `127.0.0.1:5432`, then `python -m alembic upgrade head` and
   confirm `/health` reports `connected`. Leave `CHIRO_MEMORY_PGVECTOR=false` —
   that server has no `vector` extension.
2. **Prove the models and migrations agree**: `python -m alembic revision
   --autogenerate -m "verify"` should produce an empty diff. Delete the generated
   file afterwards. This is the one check that would catch a model/migration drift
   across all 8 revisions at once.
3. **Walk the MVP flow end to end** against that live database: create an account,
   then `POST /api/v1/agent/message` with `"Catat makan 35 ribu."` and read the
   transaction back. Then the new grade path: `"catat nilai UTS 85"`.
4. **Push to a remote** so the CI workflow actually runs at least once.
5. Frontend dashboard (spec §20).
