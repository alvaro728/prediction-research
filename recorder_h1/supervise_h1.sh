#!/usr/bin/env bash
# Restart Hugo's REST recorder (via run_h1_box.py) whenever it exits.
# systemd runs this in the foreground. Stop with: systemctl stop pr-h1-recorder
# or: kill "$(cat "$H1_OUT/supervisor.pid")"
set -u
BASE=${H1_BASE:-/opt/prediction-research}
REPO=${PR_REPO:-$BASE}
OUT=${H1_OUT:-/var/lib/prediction-research/data/h1}
LOG=${H1_LOG:-/var/lib/prediction-research/data/logs/h1.log}
PY=${H1_PYTHON:-$BASE/.venv/bin/python}
COINS=${H1_COINS:-BTC,ETH,SOL,XRP}
PRE=${H1_PRE:-120}
DEPTH=${H1_DEPTH:-20}
SETTLE=${H1_SETTLEMENT_TIMEOUT:-300}
export PR_REPO="$REPO"
export PR_RATE_BUDGET=${PR_RATE_BUDGET:-1}
export PR_RATE_ROLE=${PR_RATE_ROLE:-h1}
export PR_RATE_STATE=${PR_RATE_STATE:-/var/lib/prediction-research/run/kalshi-rate.json}
export H1_MIN_SPACING=${H1_MIN_SPACING:-0.15}
export PR_H1_PRE_SECONDS=${PR_H1_PRE_SECONDS:-$PRE}
mkdir -p "$OUT" "$(dirname "$LOG")" "$(dirname "$PR_RATE_STATE")"
et() { TZ=America/New_York date '+%Y-%m-%d %H:%M:%S %Z'; }
echo $$ > "$OUT/supervisor.pid"
child=0
trap 'echo "$(et) [supervisor] stop requested" >> "$LOG"; if [ "$child" -gt 0 ]; then kill -TERM "$child" 2>/dev/null || true; wait "$child" 2>/dev/null || true; fi; exit 0' TERM INT
fails=0
while true; do
  start=$(date +%s)
  echo "$(et) [supervisor] starting recorder coins=$COINS pre=$PRE depth=$DEPTH" >> "$LOG"
  if ! cd "$REPO"; then
    echo "$(et) [supervisor] cannot cd $REPO" >> "$LOG"
    sleep 10 || true
    continue
  fi
  # Public REST only. Drop any key the environment inherited.
  env -u KALSHI_KEY_ID -u KALSHI_PRIVATE_KEY_PATH -u KALSHI_BASE \
    "$PY" -u "$BASE/recorder_h1/run_h1_box.py" --mode rest --coins "$COINS" \
    --pre "$PRE" --depth "$DEPTH" --settlement-timeout "$SETTLE" --out "$OUT" >> "$LOG" 2>&1 &
  child=$!
  echo "$child" > "$OUT/recorder.pid"
  wait "$child"
  rc=$?
  child=0
  up=$(( $(date +%s) - start ))
  echo "$(et) [supervisor] recorder exited rc=$rc after ${up}s" >> "$LOG"
  if [ "$up" -lt 60 ]; then fails=$((fails + 1)); else fails=0; fi
  if [ "$fails" -gt 5 ]; then delay=120; else delay=$((5 * (fails + 1))); fi
  sleep "$delay" || true
done
