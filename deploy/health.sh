#!/usr/bin/env bash
# Collector health: last-write ages, H13 coverage for the current New York week, clock.
# Writes $DATA_DIR/health/status.json. Exits 1 when something is flagged.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export DATA_DIR=${DATA_DIR:-/var/lib/prediction-research/data}
PY=${HEALTH_PYTHON:-$ROOT/.venv/bin/python}
if [[ ! -x "$PY" ]]; then
  PY=${PYTHON:-python3}
fi
exec "$PY" -m collectors.health --data "$DATA_DIR"
