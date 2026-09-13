#!/usr/bin/env bash
# Apply database migrations.
#
#   ./scripts/migrate.sh              # upgrade to head
#   ./scripts/migrate.sh downgrade -1 # any other alembic subcommand works too
#
# Requires a reachable PostgreSQL; see .env.
#
# Note: this calls `python -m alembic` rather than the bare `alembic` script.
# `conda run` does not reliably prefer the env's Scripts directory, so a bare
# `alembic` can silently resolve to the *base* environment's version, which then
# fails on the project's dependencies. `python -m` pins it to this env.
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ $# -eq 0 ]]; then
  set -- upgrade head
fi

echo "Running: python -m alembic $*"
exec conda run --no-capture-output -n chiro python -m alembic "$@"
