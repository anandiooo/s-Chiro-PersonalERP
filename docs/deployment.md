# Deployment

Target: a small VPS (~2 vCPU, 2–4 GB RAM, 40–80 GB SSD), no GPU.

## Local / single-host with Docker Compose

```bash
cp .env.example .env      # edit: strong CHIRO_POSTGRES_PASSWORD
docker compose up -d --build
docker compose exec api alembic upgrade head
curl localhost:8000/health
```

Compose starts PostgreSQL (pgvector image) and the API, with a healthcheck so the
API waits for the database.

> The pgvector image is used so the extension is *available*; it is not required.
> The schema installs on a plain PostgreSQL — `CHIRO_MEMORY_PGVECTOR` defaults to
> `false`. Set it to `true` **before the first `alembic upgrade head`** if you want
> the native vector column and HNSW index.

## What the image does

`Dockerfile` builds the `chiro` conda environment from `environment.yml` on a
miniconda base, puts that environment's `bin` first on `PATH`, copies the source,
creates a non-root user (`uid 10001`) and runs uvicorn. Migrations are a separate
step on purpose: a container that migrates on start can corrupt state when several
replicas race.

The container calls `python -m uvicorn` directly rather than through
`conda run`. `conda run` needs write access to conda's own directories, which are
root-owned, so it fails under the non-root user the image runs as.

The image is larger than a slim-python build because of the conda base — an
accepted trade-off for a reproducible environment from a single `environment.yml`.

## Enabling the chat channel

```bash
CHIRO_TELEGRAM_ENABLED=true
CHIRO_TELEGRAM_BOT_TOKEN=<from @BotFather>
CHIRO_TELEGRAM_ALLOWED_CHAT_IDS=<your chat id>   # empty = deny everyone
CHIRO_TELEGRAM_WEBHOOK_SECRET=<random string>
```

Register the webhook with Telegram:

```bash
curl -X POST "https://api.telegram.org/bot$TOKEN/setWebhook" \
  -d "url=https://your-host/api/v1/telegram/webhook" \
  -d "secret_token=$CHIRO_TELEGRAM_WEBHOOK_SECRET"
```

OpenClaw, when used, sits in front of the same endpoint; the adapter contract does
not change.

## Enabling automation

```bash
CHIRO_SCHEDULER_ENABLED=true
```

**Enable this on exactly one instance.** The scheduler is an in-process asyncio
loop; a second instance would run every job twice. A restart during a job's window
skips that run rather than queueing it — acceptable for a personal system, and it
avoids adding a broker (spec RULE 11).

Jobs: `daily_priorities` (24 h), `deadline_reminders` (12 h),
`spending_anomalies` (24 h), `weekly_review` (7 d). With no chat channel
configured, output goes to the log via `LogNotifier`.

## Reverse proxy and TLS

Terminate TLS at nginx or Caddy and proxy to `127.0.0.1:8000`. Example Caddy
config:

```
chiro.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

Caddy obtains and renews certificates automatically.

## Firewall

Allow only 22 (SSH, key-based), 80 and 443. Do not expose 5432 — PostgreSQL
should listen on the compose network only. UFW:

```bash
ufw default deny incoming
ufw allow 22/tcp && ufw allow 80/tcp && ufw allow 443/tcp
ufw enable
```

## Backups

```bash
# nightly dump, kept for 14 days
docker compose exec -T db pg_dump -U chiro chiro | gzip > "chiro-$(date +%F).sql.gz"
find . -name 'chiro-*.sql.gz' -mtime +14 -delete
```

Store dumps off the VPS (external disk or object storage). Restore with
`gunzip -c dump.sql.gz | docker compose exec -T db psql -U chiro chiro`.

Verify a restore periodically — an untested backup is not a backup.

## Deploys

```bash
git pull
docker compose up -d --build
docker compose exec api alembic upgrade head
curl -fsS localhost:8000/health
```

Never deploy when tests are failing. `restart: unless-stopped` is set on both
services so the stack returns after a reboot.

## Monitoring

`/health` reports database connectivity and is enough for an uptime check. All
logs are single-line JSON on stdout with a correlation id, so `docker compose logs`
is greppable. OpenTelemetry is deliberately not installed yet — adding a
collection stack before there is anything to measure would violate RULE 11.
