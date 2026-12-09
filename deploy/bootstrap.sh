#!/usr/bin/env bash
# Turn a fresh Ubuntu/Debian machine into the Prediction Research collector host.
# Idempotent. Re-run after a git pull. Pass --dry-run to print actions and change nothing.
set -euo pipefail

DRY_RUN=0
if [[ "${1:-}" == "--dry-run" ]]; then
  DRY_RUN=1
elif [[ $# -gt 0 ]]; then
  echo "usage: sudo deploy/bootstrap.sh [--dry-run]" >&2
  exit 2
fi

if [[ "$DRY_RUN" != "1" && "$(id -u)" -ne 0 ]]; then
  echo "run as root: sudo deploy/bootstrap.sh" >&2
  exit 1
fi

SOURCE=$(cd "$(dirname "$0")/.." && pwd)
TARGET=${PR_TARGET:-/opt/prediction-research}
DATA=${PR_DATA:-/var/lib/prediction-research}
H1_SHA=9298767765c93b8b7b3d5d258dfb80c287d94690
ORIGIN=https://github.com/alvaro728/prediction-research.git

run() {
  if [[ "$DRY_RUN" == "1" ]]; then
    printf 'dry-run:'
    printf ' %q' "$@"
    printf '\n'
  else
    "$@"
  fi
}

have_systemd() {
  [[ -d /run/systemd/system ]]
}

sysd() {
  if [[ "$DRY_RUN" == "1" ]]; then
    printf 'dry-run:'
    printf ' %q' systemctl "$@"
    printf '\n'
    return 0
  fi
  if ! have_systemd; then
    echo "systemd is not pid 1; skipped: systemctl $*"
    return 0
  fi
  systemctl "$@"
}

echo "prediction-research bootstrap (source $SOURCE)"

if [[ "$DRY_RUN" == "1" ]]; then
  echo "dry-run: no packages, users, files, or units will be changed"
fi

# --- packages ---
if [[ "$DRY_RUN" == "1" ]]; then
  echo "dry-run: apt-get install git chrony rclone ca-certificates curl python3.12 or deadsnakes or uv"
else
  export DEBIAN_FRONTEND=noninteractive
  apt-get update
  apt-get install -y git chrony rclone ca-certificates curl python3 python3-venv
  if ! command -v python3.12 >/dev/null 2>&1; then
    if [[ -r /etc/os-release ]]; then
      # shellcheck disable=SC1091
      . /etc/os-release
      if [[ "${ID:-}" == "ubuntu" ]]; then
        apt-get install -y software-properties-common || true
        add-apt-repository -y ppa:deadsnakes/ppa
        apt-get update
        apt-get install -y python3.12 python3.12-venv python3.12-dev || true
      fi
    fi
  fi
  if ! command -v python3.12 >/dev/null 2>&1; then
    echo "distro has no Python 3.12; installing a uv-managed CPython 3.12"
    curl -fsSL https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh
    uv python install 3.12
  fi
fi

if command -v python3.12 >/dev/null 2>&1; then
  PY=python3.12
elif command -v uv >/dev/null 2>&1; then
  PY=$(uv python find 3.12)
else
  PY=python3
  if [[ "$DRY_RUN" != "1" ]]; then
    echo "Python 3.12 is not available" >&2
    exit 1
  fi
fi
echo "python: ${PY} $(${PY} -V 2>/dev/null || echo '(dry-run, not executed)')"

# --- service user and directories ---
if ! id pr >/dev/null 2>&1; then
  run useradd --system --user-group --home-dir "$DATA" --shell /usr/sbin/nologin --no-create-home pr
fi
run install -d -o pr -g pr -m 0750 \
  "$DATA" "$DATA/data" "$DATA/data/logs" "$DATA/data/h1" "$DATA/data/h13" \
  "$DATA/data/scanner" "$DATA/data/health" "$DATA/run" "$DATA/.config/rclone"
run install -d -m 0755 /etc/prediction-research /opt

# --- clock: system UTC, apps log ET themselves ---
if [[ "$DRY_RUN" == "1" ]]; then
  echo "dry-run: timedatectl set-timezone UTC"
else
  if command -v timedatectl >/dev/null 2>&1 && have_systemd; then
    timedatectl set-timezone UTC || true
  fi
  ln -sfn /usr/share/zoneinfo/UTC /etc/localtime
  echo UTC > /etc/timezone
fi

# --- swap on 1 GB shapes ---
mem_kb=$(awk '/MemTotal:/ {print $2}' /proc/meminfo)
echo "memory: ${mem_kb} kB"
if [[ "$mem_kb" -lt 2097152 ]]; then
  if [[ "$DRY_RUN" == "1" ]]; then
    echo "dry-run: would add a 2 GB swapfile (RAM reports under 2 GB)"
  elif ! swapon --show | awk '{print $1}' | grep -qx /swapfile; then
    if ! fallocate -l 2G /swapfile 2>/dev/null; then
      dd if=/dev/zero of=/swapfile bs=1M count=2048 status=progress
    fi
    chmod 600 /swapfile
    mkswap /swapfile
    swapon /swapfile
    grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
    echo 'vm.swappiness=10' > /etc/sysctl.d/99-prediction-research.conf
    sysctl -w vm.swappiness=10 >/dev/null
    echo "swap: 2 GB at /swapfile"
  else
    echo "swap: /swapfile already on"
  fi
else
  echo "swap: not added (RAM is at least 2 GB)"
fi

# --- chrony: several public pools; note Google's leap smear ---
if [[ "$DRY_RUN" != "1" ]]; then
  if systemctl list-unit-files systemd-timesyncd.service >/dev/null 2>&1; then
    systemctl disable --now systemd-timesyncd || true
  fi
  install -m 0644 "$SOURCE/deploy/chrony/prediction-research.conf" /etc/chrony/prediction-research.conf
  if [[ -f /etc/chrony/chrony.conf ]] && ! grep -q 'prediction-research.conf' /etc/chrony/chrony.conf; then
    printf '\ninclude /etc/chrony/prediction-research.conf\n' >> /etc/chrony/chrony.conf
  fi
  if have_systemd; then
    systemctl enable --now chrony
    systemctl restart chrony || true
  fi
  if getent group chrony >/dev/null; then
    usermod -aG chrony pr || true
  fi
else
  echo "dry-run: install chrony snippet and enable chrony (time.cloudflare.com, pool.ntp.org, time.google.com)"
fi

# --- code ---
if git -C "$SOURCE" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  if git -C "$SOURCE" cat-file -e "${H1_SHA}^{commit}" 2>/dev/null \
      && git -C "$SOURCE" merge-base --is-ancestor "$H1_SHA" HEAD; then
    echo "H1 recorder: $H1_SHA is in this checkout (record_15m.py unmodified; wrapper in recorder_h1/)"
  else
    echo "WARNING: $H1_SHA is not an ancestor. The H1 unit expects that recorder." >&2
  fi
fi

if [[ "$SOURCE" != "$TARGET" ]]; then
  if [[ -d "$TARGET/.git" ]]; then
    run git -C "$TARGET" fetch "$SOURCE" HEAD
    run git -C "$TARGET" checkout --detach FETCH_HEAD
  elif [[ -d "$SOURCE/.git" ]]; then
    run git clone "$SOURCE" "$TARGET"
  else
    run mkdir -p "$TARGET"
    run rsync -a --delete --exclude .venv --exclude data "$SOURCE/" "$TARGET/"
  fi
  if [[ "$DRY_RUN" != "1" && -d "$TARGET/.git" ]]; then
    if git -C "$TARGET" remote get-url origin >/dev/null 2>&1; then
      git -C "$TARGET" remote set-url origin "$ORIGIN"
    else
      git -C "$TARGET" remote add origin "$ORIGIN"
    fi
    git config --system --add safe.directory "$TARGET" || true
  fi
fi
CODE=$TARGET
if [[ ! -d "$CODE/recorder" && "$DRY_RUN" == "1" ]]; then
  CODE=$SOURCE
fi

# --- venv ---
VENV="$TARGET/.venv"
REQ="$CODE/requirements.txt"
if [[ "$DRY_RUN" == "1" ]]; then
  echo "dry-run: $PY -m venv $VENV && pip install -r requirements.txt (pyarrow/duckdb optional if no wheel)"
else
  if [[ ! -x "$VENV/bin/python" ]]; then
    "$PY" -m venv "$VENV"
  fi
  "$VENV/bin/pip" install --upgrade pip
  if ! "$VENV/bin/pip" install -r "$REQ"; then
    echo "requirements.txt did not install as a set; retrying per line. pyarrow and duckdb may be skipped."
    optional=" pyarrow duckdb "
    while IFS= read -r line || [[ -n "$line" ]]; do
      spec=${line%%#*}
      spec=$(echo "$spec" | tr -d '[:space:]')
      [[ -z "$spec" ]] && continue
      name=$(printf '%s' "$spec" | sed 's/[<>=!].*//')
      if ! "$VENV/bin/pip" install "$spec"; then
        case "$optional" in
          *" $name "*) echo "optional $name has no usable wheel on this arch; continuing" ;;
          *) echo "required package failed: $spec" >&2; exit 1 ;;
        esac
      fi
    done < "$REQ"
  fi
  chown -R pr:pr "$TARGET" "$DATA"
fi

# --- env files (never overwrite an operator's copy) ---
install_env() {
  local name="$1"
  local dest="/etc/prediction-research/$name"
  if [[ -f "$dest" ]]; then
    echo "env: keeping $dest"
    return
  fi
  if [[ "$DRY_RUN" == "1" ]]; then
    echo "dry-run: install $SOURCE/deploy/env/$name.example -> $dest"
    return
  fi
  install -m 0640 -o root -g pr "$SOURCE/deploy/env/$name.example" "$dest"
}

install_env h1.env
install_env h13.env
install_env scanner.env
install_env backup.env
install_env rotate.env

# --- units ---
if [[ "$DRY_RUN" == "1" ]]; then
  echo "dry-run: install deploy/systemd/pr-*.service and pr-*.timer, enable host units, leave pr-scanner-watch disabled"
else
  shopt -s nullglob
  for unit in "$SOURCE"/deploy/systemd/pr-*.service "$SOURCE"/deploy/systemd/pr-*.timer; do
    install -m 0644 "$unit" "/etc/systemd/system/$(basename "$unit")"
  done
  if have_systemd; then
    install -d /etc/systemd/journald.conf.d
    cat > /etc/systemd/journald.conf.d/prediction-research.conf <<'EOF'
[Journal]
SystemMaxUse=200M
MaxRetentionSec=2week
EOF
    systemctl restart systemd-journald || true
  fi
  sysd daemon-reload
  sysd enable --now pr-h1-recorder.service
  sysd enable --now pr-h13-collector.service
  sysd enable --now pr-clock-check.timer
  sysd enable --now pr-health.timer
  sysd enable --now pr-backup.timer
  sysd enable --now pr-rotate.timer
  sysd disable pr-scanner-watch.service || true
fi

echo
echo "======== host summary ========"
echo "user: pr (home $DATA)"
echo "code: $TARGET"
echo "data: $DATA/data"
echo "timezone: UTC (collector log lines are America/New_York; JSONL timestamps stay UTC)"
echo "H1: pr-h1-recorder -> recorder_h1/supervise_h1.sh -> run_h1_box.py"
echo "    --mode rest --coins BTC,ETH,SOL,XRP --pre 120 --depth 20 --settlement-timeout 300"
echo "    recorder revision $H1_SHA (unmodified record_15m.py) plus the shared 0.15s limiter"
echo "H13: pr-h13-collector (KXTSAW KXTSAD KXHIGHNY KXRAIN KXYTVIEWSW)"
echo "scanner: pr-scanner-watch is installed and NOT enabled (48h, 60s). Start it on demand."
echo "rate file: $DATA/run/kalshi-rate.json (H1 priority in the last 120s of each quarter-hour)"
if [[ "$DRY_RUN" == "1" ]]; then
  echo "dry-run complete"
  exit 0
fi
echo "units:"
systemctl --no-pager --plain is-enabled pr-h1-recorder.service pr-h13-collector.service \
  pr-scanner-watch.service pr-clock-check.timer pr-health.timer pr-backup.timer pr-rotate.timer 2>/dev/null || true
if command -v chronyc >/dev/null 2>&1; then
  chronyc tracking 2>/dev/null | awk '/^System time|^Leap status|^Stratum/ {print}' || echo "chrony: tracking not ready yet"
fi
df -h "$DATA" | awk 'NR==1 || NR==2 {print}'
echo
echo "Next: edit /etc/prediction-research/backup.env on this machine only, then:"
echo "  sudo systemctl start pr-backup.service"
echo "  sudo systemctl status pr-h1-recorder pr-h13-collector"
echo "See deploy/README.md to verify each collector."
