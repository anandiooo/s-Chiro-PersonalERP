#!/usr/bin/env bash
# Start the CHIRO API locally.
#
#   ./scripts/run.sh [--reload] [port]
#
# Assumes the 'chiro' conda environment exists (see environment.yml) and that
# PostgreSQL is reachable per .env. Migrations are a separate step: ./scripts/migrate.sh
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ ! -f .env ]]; then
  echo "No .env found - copying .env.example (edit it before production use)."
  cp .env.example .env
fi

PORT="${2:-8000}"
RELOAD_FLAG="${1:---reload}"
if [[ "$RELOAD_FLAG" != "--reload" && "$RELOAD_FLAG" != "--no-reload" ]]; then
  PORT="$RELOAD_FLAG"
  RELOAD_FLAG="--reload"
fi

UVICORN_ARGS=(-m uvicorn apps.api.main:app --host 0.0.0.0 --port "$PORT")
if [[ "$RELOAD_FLAG" == "--reload" ]]; then
  UVICORN_ARGS+=(--reload)
fi

echo "Starting CHIRO API on port $PORT ..."
exec conda run --no-capture-output -n chiro python "${UVICORN_ARGS[@]}"
