# Architecture

Chiro is a **modular monolith**: one deployable application, with the seams
already cut so pieces can be extracted later if they ever need to be.

```
                 Telegram / OpenClaw / HTTP
                            |
                            v
                    apps/api  +  apps/agent
                            |
              +-------------+-------------+
              |                           |
              v                           v
        agent/tools                  agent/memory
        (controlled capabilities)    (context only)
              |
              v
        domains/*/service.py          <- business logic lives here
              |
              v
        domains/*/repository.py       <- the only place that speaks SQL
              |
              v
          PostgreSQL
```

## Layers and what may call what

| Layer | Location | May call | Must not do |
|-------|----------|----------|-------------|
| API / router | `apps/api`, `domains/*/router.py` | services | touch repositories or SQL |
| Agent nodes | `apps/agent/nodes` | tools, planners, memory | contain business rules |
| Tools | `agent/tools/*` | services | touch repositories or SQL |
| Services | `domains/*/service.py` | repositories, other services | issue raw SQL by hand |
| Repositories | `domains/*/repository.py` | the session | contain business rules |
| Core | `core/` | nothing domain-specific | know about domains |

The dependency direction is one-way. A domain never imports another domain's
router or tool; when two domains genuinely interact (a task belongs to a
project) the lower-level repository is used for the existence check and the
relationship is expressed in the schema with a real foreign key.

## Why these choices

**One deployable app.** The spec's target runs on a 2 vCPU / 2–4 GB VPS with no
GPU. Microservices, a broker, or a separate vector database would add failure
modes and cost without buying anything at this scale.

**Services own the rules.** Every rule that must be true — a transfer is not
income, a task cannot depend on itself, stock cannot go negative — lives in a
service or a database constraint. Nothing important is encoded in a prompt.

**Deterministic-first agent.** Intent classification, entity extraction, planning
and grade arithmetic are plain Python. The LLM is used to phrase answers and, when
rules fail, to classify. That keeps cost near zero and behaviour testable.

**Verification after every write.** Services re-read the row they just wrote and
compare it to what they intended. A mismatch is audited as a failure and raises,
so a caller can never report a success that did not happen.

## Request flow, concretely

A Telegram message "Catat makan 35 ribu" travels like this:

1. `infrastructure/telegram/adapter.py` parses the update and checks the chat
   allow-list (empty list ⇒ deny everyone).
2. `apps/agent/graph.py` runs the pipeline:
   `understand → retrieve → plan → permissions → execute → verify → respond → memory`.
3. `understand` matches `log_expense` by keyword — no LLM call.
4. `plan` extracts `35000` and `food` from the text and resolves the account
   (`agent/planner/extraction.py`, `agent/planner/planner.py`).
5. `permissions` checks the caller's granted level. A chat message is not
   pre-approved, so an EXECUTE tool is moved to `pending_approval` and the user is
   asked to confirm.
6. Once approved, `execute` runs `finance.create_expense`, which validates input,
   writes the row, re-reads it, and writes an audit entry.
7. `verify` confirms the tool reported success *and* returned an entity id.
8. `respond` phrases the result — through the LLM if one is configured, otherwise
   with a deterministic template that is always available.

## Directory map

```
apps/api/main.py            FastAPI app factory, /health, routers
apps/agent/                 state, context, nodes, graph runner, HTTP router, prompts
agent/llm/                  provider contract + mock + OpenAI-compatible + routing
agent/tools/                tool base class, registry, per-domain tools, serializers
agent/planner/              intent classification, entity extraction, planning
agent/permissions/          permission levels and the deterministic checker
agent/memory/               memory contract (types + store interface)
agent/evaluator/            reserved for evaluation harnesses (currently empty)
core/                       config, logging, audit, shared enums, DB base
domains/                    finance, projects, tasks, education, assets,
                            inventory, documents — each models/schemas/repository/
                            service/router
infrastructure/database/    engine, session factory, get_session dependency
infrastructure/memory/      embeddings, memory model, store (native pgvector or
                            portable JSONB, chosen by CHIRO_MEMORY_PGVECTOR)
infrastructure/telegram/    Bot API client, channel adapter, webhook router
infrastructure/automation/  scheduler, jobs, notifiers
infrastructure/{github,notion,calendar}/
                            integrations: client (transport + credentials),
                            adapter (Chiro concepts → vendor payload), router.
                            Each is disabled by default and 404s until enabled.
migrations/versions/        Alembic revisions 0001..0008
scripts/                    run / migrate / check / seed helpers
tests/                      pytest suite (no network, no API keys)
```

## Deliberate deviations from the spec

- **LangGraph is not a dependency.** The spec lists LangGraph under the agent
  stack. The pipeline is implemented as an explicit runner whose nodes have
  exactly the shape a LangGraph `StateGraph` node has — `async (state, ctx) ->
  state`. Rationale: it works today with no extra dependency, it is fully
  testable without a model, and swapping in LangGraph later means wiring the same
  functions into a graph, not rewriting them (spec RULE 12). `apps/agent/graph.py`
  documents this at the point of decision.
- **Embeddings are a deterministic hashing embedder.** Downloading a model
  conflicts with the "keep local development lightweight" constraint (spec 28).
  The `Embedder` interface makes a real provider a drop-in change.
- **pgvector is optional, not required.** The spec names pgvector for memory
  (spec 11). It is used when `CHIRO_MEMORY_PGVECTOR=true`, but the default is a
  `JSONB` embedding column with cosine similarity computed in Python — because
  making the *whole ERP schema* depend on an optional feature's extension meant
  Chiro could not be installed at all on a PostgreSQL without pgvector. One
  setting is read by both the ORM and the migrations, so the two cannot disagree;
  see [`database.md`](database.md).
