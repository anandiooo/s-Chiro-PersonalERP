# Database

PostgreSQL, SQLAlchemy 2.0 (async) and Alembic. Every schema change is a
migration; production is never altered by hand.

## Configuration

One source of truth: `core/config.py`. The async URL is derived from the
`CHIRO_POSTGRES_*` variables, and the same URL is injected into `migrations/env.py`
so Alembic and the app never disagree.

```
postgresql+asyncpg://user:password@host:port/database
```

## Migrations

| Revision | Contents |
|----------|----------|
| `0001_enable_pgvector` | `CREATE EXTENSION vector` — **only when `CHIRO_MEMORY_PGVECTOR=true`**, otherwise a no-op |
| `0002_finance_tables` | `accounts`, `transactions`, `audit_logs` |
| `0003_projects_tasks` | `projects`, `milestones`, `tasks`, `task_dependencies` |
| `0004_education` | `universities`, `instructors`, `courses`, `assignments`, `exams` |
| `0005_assets_inventory` | `assets`, `inventory_items` |
| `0006_memory` | `memories` — `vector(64)` + HNSW, or `JSONB`, per the same flag |
| `0007_documents` | `documents` |
| `0008_idempotency` | `transactions.idempotency_key` (nullable) + a unique index — a retried financial write violates the index instead of posting twice |

```bash
python -m alembic upgrade head      # or: ./scripts/migrate.sh
python -m alembic downgrade -1
python -m alembic upgrade head --sql    # offline SQL, no database needed
```

Use `python -m alembic` rather than a bare `alembic`: `conda run` does not reliably
put the environment's `Scripts` directory first, so the bare name can resolve to a
different environment's Alembic (and fail on Chiro's imports).

### pgvector is optional

The whole ERP schema installs on a **plain PostgreSQL** with no `vector`
extension. `CHIRO_MEMORY_PGVECTOR` picks how the memory embedding is stored, and
it is read by *both* the ORM (`infrastructure/memory/models.py`) and the
migrations, so the two can never disagree:

| `CHIRO_MEMORY_PGVECTOR` | `memories.embedding` | Similarity search | Requires |
|---|---|---|---|
| `false` (default) | `JSONB` | cosine in Python, over a bounded window | nothing |
| `true` | `vector(64)` + HNSW index | `<=>` in SQL, index-backed | the `vector` extension |

Offline generation (`alembic upgrade head --sql`) is verified to emit correct DDL in
both modes. An `alembic revision --autogenerate` run — which is what actually proves
the models and migrations agree — has **not** been done, because autogenerate needs a
live connection and no PostgreSQL with the project's credentials has been reachable
yet. Treat the empty-diff check as outstanding, not as passing.

> **This is a schema switch, not a runtime toggle.** Set it *before* the first
> `alembic upgrade head`. Flipping it on an already-migrated database needs a new
> revision that converts the column — Alembic will not re-run `0001`/`0006`.
>
> The switch is deliberately *not* consulted at runtime: `SqlMemoryStore` also
> checks the dialect, so a `pgvector=true` store pointed at a JSONB column, or at
> SQLite, uses the portable path instead of emitting `<=>` against the wrong type.

## Two conventions worth knowing

**Enums store their lowercase values.** Every `Enum` column passes
`values_callable=enum_values` from `core/db_base.py`. Without it SQLAlchemy
persists member *names* (`"CASH"`) while the migrations declare the PostgreSQL
enum with member *values* (`"cash"`) — a mismatch that only shows up against a
real server.

**Money is `Numeric(18, 2)` / `Decimal`, never float.** Floating point cannot
represent 0.1 exactly; a personal ledger accumulates that error. Amounts are
stored as positive magnitudes and interpreted through `transaction_type`.

## Tables

### Finance
- **accounts** — name, type (`cash|bank|credit|ewallet|other`), currency, active.
- **transactions** — date, description, category, `amount NUMERIC(18,2)`,
  `transaction_type` (`income|expense|transfer`), `account_id`,
  `counterparty_account_id` (the far leg of a transfer), `extra_data JSONB`.
  Indexed on date, account, category and type.
- **audit_logs** — action, source, entity type/id, arguments, result, success,
  correlation id. Domain-neutral: every domain writes here via `core.audit`.

### Projects and tasks
- **projects** — name, description, status, priority, `progress 0..100`
  (CHECK constraint), start/due dates.
- **milestones** — project FK (CASCADE), name, due date, `completed_at`,
  position. Progress can be derived deterministically from milestone completion.
- **tasks** — title, description, status, priority, due date, estimated minutes
  (> 0 when present), project FK (SET NULL), tags JSON, `completed_at`.
- **task_dependencies** — `(task_id, depends_on_id)`, unique, with a CHECK that a
  task cannot depend on itself. Cycles are rejected by the service.

### Education
- **universities**, **instructors**, **courses** (credits > 0).
- **assignments** / **exams** — course FK (CASCADE), title, due/exam date,
  `weight_percent` (0..100), `max_score` > 0, and a NULLable `score` where NULL
  means "not graded yet".

### Assets, inventory, documents
- **assets** — category, condition, purchase date/price, current value, serial,
  warranty, notes. Non-negative CHECK on values.
- **inventory_items** — quantity and min_quantity with non-negative CHECKs, unit,
  location. Low stock is `quantity <= min_quantity`, evaluated in SQL.
- **documents** — metadata plus `file_ref`. Binaries are never stored in the
  database (spec 7.7).

### Memory
- **memories** — content, `memory_type`, `embedding` (`vector(64)` with an HNSW
  cosine index when `CHIRO_MEMORY_PGVECTOR=true`, otherwise `JSONB`), source,
  conversation id. Context only — never a source of ERP truth.

## Integrity

Business rules are backed by the database, not only by application code:

- foreign keys with deliberate `ON DELETE` behaviour (`CASCADE` for owned rows,
  `RESTRICT` for financial references, `SET NULL` for soft links);
- CHECK constraints for ranges that must never be violated (progress, weights,
  quantities, non-negative money);
- unique constraints where a duplicate is meaningless (task dependencies);
- indexes on the columns actually filtered by (dates, statuses, foreign keys).
