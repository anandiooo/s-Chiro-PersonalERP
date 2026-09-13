# CHIRO

**Personal Enterprise Operating System** — a personal ERP plus an AI agent.

Chiro is built on one rule: the ERP is the source of truth, the LLM is only the
interface. Ask "what is my balance?" and the number comes from PostgreSQL, never
from model memory.

```
Telegram / HTTP
      |
      v
   Agent  ──> Tools ──> Services ──> Repositories ──> PostgreSQL
      |
      └──> Memory (pgvector, contextual only)
```

## What works today

| Area | State |
|------|-------|
| Finance (accounts, transactions, transfers, summaries, anomalies, audit) | ✅ |
| Projects (milestones, progress, statuses) | ✅ |
| Tasks (dependencies, overdue/upcoming, priorities) | ✅ |
| Education (courses, assignments, exams, grades, projection) | ✅ |
| Assets, Inventory, Documents | ✅ |
| Agent (intent → plan → permissions → execute → verify → respond) | ✅ |
| Memory (selective retrieval; pgvector optional) | ✅ |
| Telegram / OpenClaw channel | ✅ |
| Scheduler (daily priorities, reminders, weekly review) | ✅ |
| Integrations (GitHub issues, Notion pages, Google Calendar) | ✅ off by default |
| Frontend (Next.js) | ⬜ not started |
| VPS deployment hardening | ⬜ not started |

See `TASK.md` for the phase-by-phase status and known gaps.

## Verified so far

| Check | Result | How |
|-------|--------|-----|
| Test suite | **413 passed** | `python -m pytest -q` |
| Lint | clean | `python -m ruff check .` (ruff 0.8.6) |
| Types | clean, 166 files | `python -m mypy .` |
| Migration chain | `0001`→`0008` compile | `python -m alembic upgrade head --sql` |
| Real server | boots, **54 paths**, `/health` 200 | uvicorn, lifespan + `/openapi.json` |
| Live PostgreSQL | **not yet run** | needs credentials in `.env` |

The server check also confirms honest degradation: with the database unreachable,
`/health` answers `200 {"status":"degraded","database":"unavailable"}` rather than
crashing.

The working tree is committed as of this pass, but the live-database steps below
are still unverified — treat the database schema as untested against a real server.

## Start Chiro

Four things must be true before the API answers: a Python environment, a reachable
PostgreSQL, a schema inside it, and config pointing at that database. Steps 1–4 are
one-time setup; step 5 is what you run every day.

Requires [Miniconda](https://docs.conda.io/) (or any conda) and PostgreSQL 14+.
Docker is optional — see "No Docker?" below.

### 1. Create the environment (once)

```bash
conda env create -f environment.yml
conda activate chiro
```

### 2. Configure (once)

```bash
cp .env.example .env
```

The defaults already work for a local PostgreSQL on `localhost:5432` with the
`chiro` / `chiro_dev_password` role, so you only need to edit `.env` if your
database differs. Everything else has a working default: the LLM provider is
`none` (the deterministic planner runs without one), memory is off, and the chat
channel and scheduler are off.

### 3. Start PostgreSQL

```bash
docker compose up -d db
```

That runs the `pgvector/pgvector:pg16` image, so the optional `vector` extension
is available if you later want `CHIRO_MEMORY_PGVECTOR=true`.

> **No Docker?** Any PostgreSQL 14+ works. Point `CHIRO_POSTGRES_*` in `.env` at it
> and skip this step. The schema needs no extensions: pgvector is opt-in via
> `CHIRO_MEMORY_PGVECTOR` (see [`docs/database.md`](docs/database.md)), and memory
> is off by default. Set that flag *before* the first `alembic upgrade head` — it is
> a schema switch, not a runtime toggle.

### 4. Create the schema (once, and after any pull that adds a migration)

```bash
python -m alembic upgrade head
```

### 5. Start the API

```bash
python -m uvicorn apps.api.main:app --reload --port 8000
```

`Ctrl-C` stops it. Either of these does the same thing:

```bash
./scripts/run.sh              # wraps the command above; creates .env if missing
./scripts/run.sh --no-reload  # production-style, no file watcher
```

> Prefer `python -m <tool>` over the bare `alembic` / `uvicorn` scripts. `conda run`
> does not reliably put the environment's `Scripts` directory first, so a bare name
> can resolve to a different environment's version.

### Verify it is running

```bash
curl localhost:8000/health
# {"status":"ok","database":"connected"}
```

`degraded` / `database: unavailable` here means the API is up but step 3 or 4 did
not take — it reports that honestly instead of crashing.

The interactive API docs are at <http://localhost:8000/docs> (54 paths).

```bash
curl -X POST localhost:8000/api/v1/finance/accounts \
  -H 'content-type: application/json' -d '{"name":"Cash"}'

curl -X POST localhost:8000/api/v1/agent/message \
  -H 'content-type: application/json' \
  -d '{"message":"Catat makan 35 ribu.","permission_level":"execute","approved":true}'
```

### Everyday commands

| Task | Command |
|------|---------|
| Start the API | `./scripts/run.sh` |
| Migrate | `./scripts/migrate.sh` |
| Demo data | `python scripts/seed_demo.py` |
| Lint + types + tests | `./scripts/check.sh` |

`seed_demo.py` creates an account, a month of transactions, projects with
milestones, tasks (including an overdue one), a graded course and inventory, all
through the domain services. It is safe to re-run.

### Optional: chat channel, scheduler, all-Docker

Turn Chiro's Telegram channel on by setting `CHIRO_TELEGRAM_ENABLED=true`, a bot
token, your chat id and a webhook secret in `.env`, then restarting the API and
pointing Telegram at `POST /api/v1/telegram/webhook` — full steps in
[`docs/deployment.md`](docs/deployment.md#enabling-the-chat-channel). An empty
allow-list denies everyone by design.

```bash
CHIRO_SCHEDULER_ENABLED=true   # daily priorities, reminders, weekly review
```

Enable the scheduler on **exactly one** instance, or every job runs twice.

### Optional: external integrations (GitHub, Notion, Google Calendar)

All three are **off by default**. While an integration is disabled its routes return
`404`, so a half-built setup is invisible rather than half-working. Turn one on in
`.env` and restart:

```bash
CHIRO_GITHUB_ENABLED=true
CHIRO_GITHUB_TOKEN=ghp_...
CHIRO_GITHUB_REPOSITORY=owner/name
```

| Integration | Env | Endpoints |
|-------------|-----|-----------|
| GitHub | `CHIRO_GITHUB_*` | `POST /api/v1/integrations/github/issues` (open an issue for a task), `GET` the same path to list open issues |
| Notion | `CHIRO_NOTION_*` | `POST /api/v1/integrations/notion/pages` (append a task as a page), `GET` to list recent pages |
| Calendar | `CHIRO_CALENDAR_*` | `POST /api/v1/integrations/calendar/events` (put a task's due date on the calendar), `GET` upcoming, `DELETE /events/{id}` |

Three things worth knowing before wiring them up:

- **Enabled without credentials returns `503`, and the message names what is
  missing** — the client refuses to construct rather than failing later on a
  request.
- **An upstream failure is `502`**, not `500`: the vendor's outage is not reported
  as Chiro's own fault. A task with no due date cannot be scheduled and returns
  `422` rather than being given an invented day.
- **The agent has no tool for any of these.** They are reachable only over the HTTP
  API, so a chat message cannot trigger one. See
  [`docs/security.md`](docs/security.md#access-control).

Google Calendar uses an OAuth2 **refresh token** (`CHIRO_CALENDAR_REFRESH_TOKEN`),
not a bearer token: a Google access token expires within the hour, so the client
exchanges the refresh token and caches the result.

To run the database *and* the API in Docker instead of steps 3 and 5, see
[`docs/deployment.md`](docs/deployment.md#local--single-host-with-docker-compose).

## Tests

```bash
python -m pytest -q     # 413 tests, no network, no API keys
python -m ruff check .
python -m mypy .
```

The suite runs against in-memory SQLite, so it needs no database and never calls a
paid API (the LLM is mocked — see `agent/llm/mock.py`).

## Documentation

- [`PROJECT_REPORT.md`](PROJECT_REPORT.md) — dated status snapshot: what's verified, what's not
- [`TASK.md`](TASK.md) — living checklist of done vs. remaining
- [`docs/architecture.md`](docs/architecture.md) — layers, rules, how a request flows
- [`docs/agent.md`](docs/agent.md) — the agent pipeline, permissions, verification
- [`docs/tools.md`](docs/tools.md) — every tool, its schema and permission level
- [`docs/database.md`](docs/database.md) — schema, migrations, money handling
- [`docs/security.md`](docs/security.md) — secrets, access control, approvals
- [`docs/deployment.md`](docs/deployment.md) — Docker, VPS, backups
- [`docs/development.md`](docs/development.md) — local workflow and conventions

## Non-negotiable rules

1. The LLM is not the database.
2. The LLM never executes arbitrary SQL.
3. The LLM never bypasses permission checks.
4. Business logic lives in services, not prompts.
5. Deterministic calculations happen in code/SQL.
6. Tools have schemas.
7. Important writes are verified after the fact.
8. State-changing actions are audited.
9. External integrations use adapters.
10. LLM providers are replaceable.
11. No infrastructure without a real requirement.
12. Working simplicity beats unmaintainable sophistication.
