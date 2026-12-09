#!/usr/bin/env bash
# H4/H5 watch. Duration defaults to 48 hours. Disabled in systemd until started.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
EVERY=${SCANNER_EVERY:-60}
DURATION=${SCANNER_DURATION:-172800}
OUT=${SCANNER_OUT:-/var/lib/prediction-research/data/scanner}
RECHECK=${SCANNER_RECHECK:-2}
FOLLOW=${SCANNER_FOLLOW:-120}
PY=${SCANNER_PYTHON:-$ROOT/.venv/bin/python}
if [[ ! -x "$PY" ]]; then
  PY=${PYTHON:-python3}
fi
if [[ -d /var/lib/prediction-research/run ]]; then
  export PR_RATE_BUDGET=${PR_RATE_BUDGET:-1}
  export PR_RATE_ROLE=${PR_RATE_ROLE:-scanner}
  export PR_RATE_STATE=${PR_RATE_STATE:-/var/lib/prediction-research/run/kalshi-rate.json}
fi
mkdir -p "$OUT"
exec "$PY" -u -m scanner.scan watch --every "$EVERY" --duration "$DURATION" \
  --recheck "$RECHECK" --follow "$FOLLOW" --out "$OUT"
