# Agent

The agent turns a sentence into a controlled sequence of tool calls, verifies what
happened, and reports it honestly.

## Pipeline

`apps/agent/graph.py::AgentRunner.run` executes eight nodes in order:

| # | Node | Responsibility | Uses an LLM? |
|---|------|----------------|--------------|
| 1 | `understand` | classify the intent | only if no rule matches |
| 2 | `retrieve_context` | pull a few relevant memories | no |
| 3 | `plan` | intent + entities → tool calls; resolve a pending approval | no |
| 4 | `check_permissions` | deterministic gate; remember held calls | **never** |
| 5 | `execute` | run the approved calls | no |
| 6 | `verify` | confirm each result | no |
| 7 | *(recover)* | retry failed non-destructive calls once | no |
| 8 | `respond` | phrase the outcome | optional |
| 9 | `memory_update` | store a summary when worth it | no |

State lives in `apps/agent/state.py::AgentState` (user, conversation, messages,
intent, retrieved context, plan, selected tools, tool results, pending approvals,
response, errors, metadata). Dependencies live in `AgentContext` (session,
registry, LLM, memory, approval store, granted level, approval flag).

## Intent classification is deterministic

`agent/planner/intent.py` holds ordered keyword rules covering English and
Indonesian — the user's actual language ("catat", "berapa", "deadline", "mending
ngerjain apa"). The first matching rule wins, and the match records which keyword
fired so behaviour can be debugged. An LLM is consulted **only** when nothing
matches, and only if a provider is configured.

## Entity extraction is deterministic

`agent/planner/extraction.py` parses:

- **money** — `35 ribu`, `35rb`, `Rp35.000`, `1.5jt`, `5 juta`. A bare small
  number (`catat makan 5`) is deliberately *not* treated as an amount: it is
  ambiguous, so the agent asks instead of guessing.
- **category** — `makan → food`, `gojek → transport`, `token listrik → utilities`.
  No match means no category, never a fabricated one.
- **dates** — `besok`, `lusa`, `minggu depan`, `3 hari lagi`, weekday names, ISO
  dates.
- **duration** — `3 jam`, `90 menit`.
- **scores** — `nilai 85`, `85/100`, `dapat 85`. A bare number is deliberately *not*
  a score: in "catat nilai Tugas 1" the `1` belongs to the component title. The
  planner resolves the component first, strips its title out of the utterance, and
  only then reads a number from what remains.

## Planning

`agent/planner/planner.py::build_plan` is pure: it receives the intent, the
utterance and a small `PlannerFacts` snapshot (accounts, courses, today) and
returns an ordered `Plan` of tool calls with fully-formed arguments. If something
cannot be resolved it returns the calls it can justify plus a `clarification`
question rather than a guess.

Documented conveniences:

- if exactly one account exists, an unnamed account is resolved to it — so "Catat
  makan 35 ribu" works out of the box. With several accounts and no name, the
  agent asks which one.
- grade projection defaults to an 85% target when the user does not state one.

## Permissions

Four levels (`agent/permissions/levels.py`): `READ`, `DRAFT`, `EXECUTE`,
`AUTONOMOUS`. The rule is deterministic and LLM-free:

1. granted level must be ≥ required level;
2. `EXECUTE` and above additionally require explicit approval.

The *caller* supplies the granted level and the approval flag — the HTTP API caps
it with `CHIRO_AGENT_MAX_PERMISSION` (default `execute`) so a caller cannot
self-grant `AUTONOMOUS`. Anything not allowed is moved to
`state.pending_approval`; it is not executed and the model has no say in it.

Permission is enforced twice: in the node and again inside `Tool.run`, so a
mis-wired node still cannot bypass the gate.

### The other half of an approval

Holding an action is only useful if the user can then approve it. When an approval
store is present (`apps/agent/approvals.py`), the held calls are remembered per
conversation and the next turn's reply decides:

- an affirmation ("ya", "ok", "lanjut", "setuju") executes the held action with
  `approved=True` — the plan node restores it and the permissions node then lets it
  through;
- a denial ("tidak", "batal", "jangan") drops it;
- anything else is planned as a fresh instruction, so "ya, catat makan 35 ribu"
  is a new expense rather than an approval of the old one.

The entry is consumed when it runs, and it is keyed by conversation, so an
approval can never be replayed or cross between chats.

## Verification

`apps/agent/nodes/verify.py` requires two things of every successful tool call:

1. it reported `success` — and the service that produced it already re-read the
   row from the database and compared it to intent;
2. a state-changing call returned an identifier for what it acted on. A "write"
   that identifies nothing is marked unverified and surfaced in `errors`.

Failed non-destructive calls are retried once (`max_retries`). Destructive calls
(`AUTONOMOUS`) are never retried — retrying a delete is exactly what spec section
16 warns against.

## Responding

`apps/agent/nodes/respond.py` always computes a deterministic answer first
(`apps/agent/prompts/formatting.py`), then optionally asks the model to phrase it.
The model receives only the compact tool results and a system prompt that forbids
inventing data and claiming unverified success. If the provider fails, the
deterministic answer is used and the failure is recorded in
`state.metadata["llm_error"]`. The user always gets a factual reply.

## Token cost

- intent classification, extraction, planning and all arithmetic are LLM-free;
- a turn with no tool results (a clarification, an approval request) makes **no**
  model call;
- prompts carry compact serialized results, never ORM objects and never the
  whole conversation;
- `agent/llm/routing.py` sends recommendation-style intents to the strong model
  when one is configured, and everything else to the cheap one.

## LLM providers

`agent/llm/base.py` defines the contract; `agent/llm/factory.py` builds the
configured one:

| `CHIRO_LLM_PROVIDER` | Implementation |
|----------------------|----------------|
| `none` (default) | no provider — deterministic path only |
| `mock` | `MockLLMProvider`, scripted, for tests and offline dev |
| `openai_compat` (also `openai`, `groq`, `openrouter`, `together`, `deepseek`, `ollama`, `lmstudio`, `local`) | `OpenAICompatProvider` over `httpx` |

Errors are mapped to `agent/llm/errors.py` so callers can distinguish a rate
limit (worth a careful retry) from a malformed response (not).

## Memory

`agent/memory/base.py` defines the store; `infrastructure/memory/` implements it
with a `memories` table. Retrieval is selective — top-k only. Memory holds context
(preferences, decisions, goals, summaries) and is never authoritative for ERP
facts.

Similarity search has two implementations behind one interface:

- **native pgvector** — `<=>` cosine distance in SQL, backed by an HNSW index;
- **portable** — cosine similarity computed in Python over a bounded window.

`CHIRO_MEMORY_PGVECTOR` selects which, and the store also checks the dialect at
runtime, so a store configured for pgvector but pointed at a `JSONB` column (or at
SQLite) takes the portable path instead of emitting SQL against the wrong type.
Memory itself is off unless `CHIRO_MEMORY_ENABLED=true`. See
[`database.md`](database.md) for the schema side.

## Adding a capability

1. add the service method (business rule lives here);
2. add a `Tool` subclass in `agent/tools/<domain>/tools.py` with an input model
   and a permission level;
3. register it in `agent/tools/registry.py::default_registry`;
4. add a deterministic formatter branch in `apps/agent/prompts/formatting.py`;
5. add a planner branch if the intent needs one;
6. add tests.
