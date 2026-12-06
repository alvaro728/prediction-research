#!/usr/bin/env bash
# Gzip sealed UTC days of collector JSONL and cap log size.
# H1 is about 650 MB/day uncompressed and about 90% of that is the Coinbase/Kraken
# spot proxy. The live UTC day stays plain text because the recorder appends to it.
# recorder.quality reads .jsonl.gz, so a compressed day is still a complete capture.
set -euo pipefail
DATA_DIR=${DATA_DIR:-/var/lib/prediction-research/data}
RETAIN_DAYS=${RETAIN_DAYS:-14}
LOG_MAX_BYTES=${LOG_MAX_BYTES:-20971520}
HEARTBEAT_MAX_BYTES=${HEARTBEAT_MAX_BYTES:-33554432}
TODAY=$(date -u +%Y-%m-%d)
mkdir -p "$DATA_DIR/logs"

gzip_named_day() {
  local file="$1" day="$2"
  if [[ -f "$file" && "$day" < "$TODAY" ]]; then
    local before after
    before=$(wc -c < "$file" | tr -d ' ')
    gzip -9 "$file"
    after=$(wc -c < "$file.gz" | tr -d ' ')
    echo "rotate: $file $before -> $after bytes"
  fi
}

shopt -s nullglob
for file in "$DATA_DIR"/h1/*.rest.jsonl; do
  base=$(basename "$file")
  day=${base%%.rest.jsonl}
  gzip_named_day "$file" "$day"
done
for file in "$DATA_DIR"/h13/jsonl/*.jsonl; do
  day=$(basename "$file" .jsonl)
  gzip_named_day "$file" "$day"
done

heartbeat="$DATA_DIR/h13/heartbeat.jsonl"
if [[ -f "$heartbeat" ]]; then
  size=$(wc -c < "$heartbeat" | tr -d ' ')
  if [[ "$size" -gt "$HEARTBEAT_MAX_BYTES" ]]; then
    rotated="$DATA_DIR/h13/heartbeat.$TODAY.jsonl"
    cp "$heartbeat" "$rotated"
    : > "$heartbeat"
    gzip -9 "$rotated"
    echo "rotate: heartbeat $size bytes, archived $rotated.gz"
  fi
fi

for log in "$DATA_DIR"/logs/*.log; do
  [[ -f "$log" ]] || continue
  size=$(wc -c < "$log" | tr -d ' ')
  if [[ "$size" -gt "$LOG_MAX_BYTES" ]]; then
    stamp=$(date -u +%Y%m%dT%H%M%SZ)
    cp "$log" "$log.$stamp"
    : > "$log"
    gzip -9 "$log.$stamp"
    echo "rotate: $log $size bytes, archived"
  fi
done

if [[ "$RETAIN_DAYS" -gt 0 ]]; then
  find "$DATA_DIR" -type f \( -name '*.jsonl.gz' -o -name '*.log.*.gz' \) -mtime "+$RETAIN_DAYS" -print -delete
fi

echo "rotate: data dir $(du -sh "$DATA_DIR" 2>/dev/null | awk '{print $1}') today=$TODAY retain_days=$RETAIN_DAYS"
