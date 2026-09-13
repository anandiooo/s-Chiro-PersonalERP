# Security

Chiro holds personal financial and academic records, so the defaults are
restrictive and the dangerous paths are explicit.

## Secrets

- All secrets come from the environment via `pydantic-settings` with the `CHIRO_`
  prefix; nothing is hardcoded and `.env` is git-ignored.
- `.env.example` contains placeholders only.
- Secret fields (`llm_api_key`, `telegram_bot_token`, `telegram_webhook_secret`,
  `github_token`, `notion_token`, `calendar_client_secret`, `calendar_refresh_token`,
  `postgres_password`) are declared with `repr=False`, so they cannot leak through a
  settings dump — which matters because settings are logged at startup.
  `database_url` is a computed field that *contains* the password, so it carries
  `repr=False` too. `tests/test_integrations.py` asserts this directly.
- The Telegram client never logs its token; the OpenAI-compatible provider never
  logs request headers. Every integration client overrides `__repr__`, and
  `infrastructure/http.py` reports an upstream failure as status + a 200-character
  body snippet, never the request headers — a token in a traceback is a token in a
  log file.
- `.dockerignore` keeps `.env`, `.git` and caches out of images.

## Access control

**Telegram** (`infrastructure/telegram/`):

- an allow-list of chat ids; **an empty list denies everyone** — the failure mode
  is "closed", not "open";
- an optional `X-Telegram-Bot-Api-Secret-Token` header check on the webhook;
- the channel is disabled entirely unless `CHIRO_TELEGRAM_ENABLED=true`;
- rejected chats are ignored silently, so the bot does not confirm its own
  existence or reveal who may use it.

**HTTP agent API**:

- a caller may *request* a permission level, but it is clamped by
  `CHIRO_AGENT_MAX_PERMISSION` (default `execute`). An HTTP caller cannot
  self-grant `AUTONOMOUS`, and therefore cannot reach destructive tools.

**External integrations** (`infrastructure/{github,notion,calendar}/`):

- each is **disabled by default**; a disabled integration's routes return `404`, so
  it is invisible rather than merely forbidden;
- each client **refuses to construct without its credentials**, and the router turns
  that into `503` — a half-configured integration fails loudly at the boundary
  instead of silently doing nothing;
- an upstream rejection becomes a typed error and a `502`; the vendor's outage is
  not reported as Chiro's own failure;
- the agent has **no tool** for any of them. They are reachable only over the HTTP
  API, so an integration cannot be triggered by a chat message.

## Permissions and approval

Levels are `READ < DRAFT < EXECUTE < AUTONOMOUS`. `EXECUTE` and above additionally
require explicit approval (`approved=true` for that turn). The check is plain
deterministic code in `agent/permissions/levels.py` and is applied twice: in the
permissions node and again inside `Tool.run`.

What this means in practice:

- reads (balance, tasks, memory search) run without approval;
- financial writes, task creation, grade recording and similar run only with both
  the level and the approval;
- deletions (`tasks.delete_task`, `assets.delete_asset`, documents) require
  `AUTONOMOUS` **and** approval, and are never retried automatically.

The LLM never decides whether an action is safe. It cannot reach a service
directly: every path goes through a registered tool, which enforces the level.

### Approving over a chat channel

A chat message is not an approval, so with `CHIRO_TELEGRAM_REQUIRE_APPROVAL=true`
(the default) Chiro holds the action and asks. The held action is remembered per
conversation (`apps/agent/approvals.py`), and the user's next message decides:

```
you  : Catat makan 35 ribu
chiro: Butuh konfirmasi kamu dulu sebelum aku jalankan:
       • finance.create_expense (butuh EXECUTE)
you  : ya
chiro: Tercatat: Rp35.000 — food.
```

Properties that matter:

- the pending entry is **consumed** when it runs, so an approval cannot be
  replayed twice;
- it is keyed by conversation, so one chat's "ya" cannot run another chat's action;
- only a short, unambiguous affirmation counts (`ya`, `ok`, `lanjut`, `setuju`...);
  a longer sentence is treated as a new instruction, and any denial word blocks it;
- "tidak" drops the pending action;
- the store is in-process and bounded — a restart loses pending approvals, which
  fails safe (you are asked again).

Setting `CHIRO_TELEGRAM_REQUIRE_APPROVAL=false` makes the user's own message count
as authorisation for routine actions. The level cap still applies, so `AUTONOMOUS`
tools remain unreachable either way.

## Database

- a non-root application user in the container (`Dockerfile`, `uid 10001`). The
  container invokes the environment's binary directly via `PATH` rather than
  through `conda run`, which would need write access to root-owned conda
  directories and so would undermine the non-root guarantee in practice;
- constraints protect integrity even if application code is bypassed (ranges,
  non-null, unique, foreign keys);
- the agent never emits SQL. Repositories are the only SQL surface, and tools call
  services, not repositories.

## Shell and external services

Chiro does **not** expose shell access to the agent, and there is no tool that
executes arbitrary commands. The external integrations (`infrastructure/github`,
`notion`, `calendar`) are reachable only through their own HTTP routers and are
deliberately **not exposed as agent tools** (see Access control above).

## Audit

Every state-changing action writes to `audit_logs` (action, source, entity,
arguments, result, success, correlation id), and the current correlation id is
attached automatically. Verification failures are audited with
`{"error": "verification_failed"}` and `success=false`, so a failed write is
visible rather than inferred from a missing row.

Never log secrets. The audit writer stores only compact argument/result blobs.

## Logging

Structured JSON on stdout, with a correlation id on every record
(`core/logging.py`). The `X-Correlation-ID` request header is honoured and echoed
back, so one user action can be traced across the API, agent, tools and services.

## Data minimisation

- asset records keep an optional serial number and nothing more identifying
  (spec 7.5);
- documents store metadata and a file reference, never the binary;
- memory stores context, not ERP facts.

## Reporting

This is a personal system, not a multi-tenant service. If you deploy it publicly,
put it behind HTTPS and a reverse proxy, keep the Telegram allow-list tight, leave
`CHIRO_AGENT_MAX_PERMISSION` at `execute` or lower, and enable the webhook secret.
