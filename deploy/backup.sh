#!/usr/bin/env bash
# Off-host copy of the collector data dir, plus an optional git branch of summaries only.
# Credentials stay in /etc/prediction-research/backup.env and in rclone's config for user pr.
# This script never prints that file. It uses `rclone copy` (remote files are kept).
# After a sealed day is gzipped locally, the matching uncompressed object is removed
# from the remote so the bucket does not keep both. Set BACKUP_PRUNE_RAW=0 to keep both.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
ENV_FILE=${BACKUP_ENV:-/etc/prediction-research/backup.env}
DATA_DIR=${DATA_DIR:-/var/lib/prediction-research/data}
if [[ -f "$ENV_FILE" ]]; then
  mode=$(stat -c %a "$ENV_FILE")
  if [[ "$mode" != "640" && "$mode" != "600" && "$mode" != "440" && "$mode" != "400" ]]; then
    echo "backup: $ENV_FILE is mode $mode; refusing to source it (use 640 root:pr)" >&2
    exit 1
  fi
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

DATA_DIR=${DATA_DIR:-/var/lib/prediction-research/data}
REMOTE=${BACKUP_REMOTE:-}
RCLONE_BIN=${RCLONE:-rclone}

if [[ -z "$REMOTE" ]]; then
  echo "backup: BACKUP_REMOTE is empty; nothing copied. Fill $ENV_FILE on the host (see deploy/env/backup.env.example)."
else
  if ! command -v "$RCLONE_BIN" >/dev/null 2>&1; then
    echo "backup: rclone is not installed" >&2
    exit 1
  fi
  echo "backup: copying $DATA_DIR to configured remote"
  "$RCLONE_BIN" copy "$DATA_DIR" "$REMOTE" \
    --exclude '**/*.tmp' --exclude '**/*.lock' --exclude 'run/**' \
    --transfers "${RCLONE_TRANSFERS:-1}" --checkers 2 --buffer-size "${RCLONE_BUFFER:-8M}"
  if [[ "${BACKUP_PRUNE_RAW:-1}" == "1" ]]; then
    shopt -s nullglob
    for gz in "$DATA_DIR"/h1/*.rest.jsonl.gz "$DATA_DIR"/h13/jsonl/*.jsonl.gz; do
      raw=${gz%.gz}
      rel=${raw#"$DATA_DIR"/}
      "$RCLONE_BIN" deletefile "$REMOTE/$rel" >/dev/null 2>&1 || true
    done
  fi
  date -u '+%Y-%m-%dT%H:%M:%SZ' > "$DATA_DIR/logs/backup-last-success"
fi

if [[ "${STATUS_GIT_PUSH:-0}" != "1" ]]; then
  exit 0
fi

KEY=${STATUS_DEPLOY_KEY:-}
DEST=${STATUS_GIT_REMOTE:-}
if [[ -z "$KEY" || -z "$DEST" || ! -f "$KEY" ]]; then
  echo "backup: STATUS_GIT_PUSH=1 needs STATUS_GIT_REMOTE and an existing STATUS_DEPLOY_KEY" >&2
  exit 1
fi
key_real=$(realpath "$KEY")
root_real=$(realpath "$ROOT")
case "$key_real" in
  "$root_real"/*)
    echo "backup: refusing a deploy key stored inside the git checkout" >&2
    exit 1
    ;;
esac
key_mode=$(stat -c %a "$KEY")
if [[ "$key_mode" != "600" && "$key_mode" != "400" ]]; then
  echo "backup: deploy key mode is $key_mode; want 600" >&2
  exit 1
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
summary_dir="$work/payload/summaries"
mkdir -p "$summary_dir"
day=$(date -u +%Y-%m-%d)
if [[ -x "$ROOT/deploy/health.sh" ]]; then
  DATA_DIR="$DATA_DIR" "$ROOT/deploy/health.sh" > "$work/health.out" || true
fi
{
  echo "{\"utc\":\"$(date -u '+%Y-%m-%dT%H:%M:%SZ')\",\"data_bytes\":$(du -sb "$DATA_DIR" | awk '{print $1}')}"
  if [[ -f "$DATA_DIR/health/status.json" ]]; then
    python3 - "$DATA_DIR/health/status.json" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1], encoding="utf-8"))
keep = {k: doc.get(k) for k in ("generated_at_utc", "generated_at_et", "ok", "faults", "h13_coverage", "clock", "disk")}
ages = {}
for name, row in (doc.get("collectors") or {}).items():
    ages[name] = {"last_write_age_s": row.get("last_write_age_s"), "stale": row.get("stale"), "enabled": row.get("enabled")}
keep["collectors"] = ages
print(json.dumps(keep, indent=2, sort_keys=True))
PY
  fi
} > "$summary_dir/$day.json"
gzip -9 -c "$summary_dir/$day.json" > "$summary_dir/$day.json.gz"
rm -f "$summary_dir/$day.json"

clone="$work/branch"
if git ls-remote "$DEST" data/collector-status 2>/dev/null | grep -q .; then
  git clone --branch data/collector-status --single-branch "$DEST" "$clone"
else
  git init -b data/collector-status "$clone"
fi
mkdir -p "$clone/summaries"
cp "$summary_dir/$day.json.gz" "$clone/summaries/"
git -C "$clone" add summaries
if git -C "$clone" diff --cached --quiet; then
  echo "backup: summary unchanged"
  exit 0
fi
git -C "$clone" -c user.email=collector@localhost -c user.name=collector \
  commit -m "collector status $day"
if [[ "$DEST" == /* || "$DEST" == file:* ]]; then
  git -C "$clone" push "$DEST" HEAD:data/collector-status
else
  GIT_SSH_COMMAND="ssh -i $key_real -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new" \
    git -C "$clone" push "$DEST" HEAD:data/collector-status
fi
echo "backup: pushed summary for $day (compressed status only, not raw captures)"
