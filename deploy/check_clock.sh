#!/usr/bin/env bash
# Fail when chrony is not synced or |system offset| is over 50 ms.
# The H1 recorder's one-second slots are not usable past that.
# Appends one JSON line under $DATA_DIR/logs/clock.jsonl and exits non-zero on failure.
set -euo pipefail

DATA_DIR=${DATA_DIR:-/var/lib/prediction-research/data}
CHRONYC=${CHRONYC:-chronyc}
MAX_MS=${CLOCK_MAX_OFFSET_MS:-50}
LOG="$DATA_DIR/logs/clock.jsonl"
mkdir -p "$(dirname "$LOG")"

offset_ms() {
  local text="$1" line num unit
  line=$(printf '%s\n' "$text" | awk -F: '/^System time/ {sub(/^[[:space:]]+/, "", $2); print $2; exit}')
  [[ -n "$line" ]] || return 1
  num=$(printf '%s\n' "$line" | awk '{print $1}')
  unit=$(printf '%s\n' "$line" | awk '{print $2}')
  awk -v n="$num" -v u="$unit" 'BEGIN {
    if (n < 0) n = -n
    if (u ~ /^seconds?$/) f = 1000
    else if (u ~ /^milliseconds?$/) f = 1
    else if (u ~ /^microseconds?$/) f = 0.001
    else if (u ~ /^nanoseconds?$/) f = 0.000001
    else exit 1
    printf "%.6f", n * f
  }'
}

field() {
  local text="$1" label="$2"
  printf '%s\n' "$text" | awk -F: -v label="$label" 'index($0, label) == 1 {
    sub(/^[[:space:]]+/, "", $2); sub(/[[:space:]]+$/, "", $2); print $2; exit
  }'
}

write_log() {
  local ok="$1" offset="$2" leap="$3" reason="$4"
  local et utc
  et=$(TZ=America/New_York date '+%Y-%m-%d %H:%M:%S %Z')
  utc=$(date -u '+%Y-%m-%dT%H:%M:%SZ')
  python3 - "$LOG" "$ok" "$offset" "$leap" "$reason" "$et" "$utc" <<'PY'
import json, sys
path, ok, offset, leap, reason, et, utc = sys.argv[1:]
row = {
    "ok": ok == "1",
    "offset_ms": None if offset == "" else float(offset),
    "leap": leap or None,
    "reason": reason or None,
    "et": et,
    "utc": utc,
}
with open(path, "a", encoding="utf-8") as handle:
    handle.write(json.dumps(row, separators=(",", ":")) + "\n")
PY
  if [[ "$(id -u)" -eq 0 ]] && id pr >/dev/null 2>&1; then
    chown pr:pr "$LOG" 2>/dev/null || true
  fi
}

text=""
if ! text=$("$CHRONYC" tracking 2>&1); then
  echo "clock: chronyc tracking failed" >&2
  printf '%s\n' "$text" >&2
  write_log 0 "" "" "chronyc_failed"
  exit 1
fi

leap=$(field "$text" "Leap status" || true)
stratum=$(field "$text" "Stratum" || true)
offset=""
reason=""
ok=1
if ! offset=$(offset_ms "$text"); then
  ok=0
  reason="unparsed_offset"
elif awk -v o="$offset" -v m="$MAX_MS" 'BEGIN { exit !(o > m) }'; then
  ok=0
  reason="offset_over_${MAX_MS}ms"
fi
if [[ "$leap" != "Normal" ]]; then
  ok=0
  reason=${reason:-leap_not_normal}
fi
if [[ "$stratum" == "0" ]]; then
  ok=0
  reason=${reason:-stratum_0}
fi

write_log "$ok" "$offset" "$leap" "$reason"
if [[ "$ok" == "1" ]]; then
  echo "clock: offset ${offset} ms, leap ${leap} (ET log line appended)"
  exit 0
fi
echo "clock: FAIL offset=${offset:-unknown} ms leap=${leap:-unknown} reason=$reason" >&2
exit 1
