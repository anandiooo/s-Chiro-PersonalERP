#!/usr/bin/env bash
# Lint, type-check and test. This is what CI runs.
#
#   ./scripts/check.sh
#
# Everything is invoked as `python -m <tool>` so it runs inside the 'chiro' env
# even when conda's Scripts directory is not first on PATH.
set -euo pipefail

cd "$(dirname "$0")/.."

echo "== ruff =="
conda run --no-capture-output -n chiro python -m ruff check .

echo "== mypy =="
conda run --no-capture-output -n chiro python -m mypy .

echo "== pytest =="
conda run --no-capture-output -n chiro python -m pytest -q

echo "All checks passed."
