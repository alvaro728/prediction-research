#!/usr/bin/env bash
# Stop the host units and remove the unit files. Data is kept unless --purge.
set -euo pipefail
PURGE=0
DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --purge) PURGE=1 ;;
    --dry-run) DRY_RUN=1 ;;
    *) echo "usage: sudo deploy/uninstall.sh [--dry-run] [--purge]" >&2; exit 2 ;;
  esac
done
if [[ "$DRY_RUN" != "1" && "$(id -u)" -ne 0 ]]; then
  echo "run as root: sudo deploy/uninstall.sh" >&2
  exit 1
fi
run() {
  if [[ "$DRY_RUN" == "1" ]]; then
    printf 'dry-run:'
    printf ' %q' "$@"
    printf '\n'
  else
    "$@"
  fi
}
units=(
  pr-h1-recorder.service pr-h13-collector.service pr-scanner-watch.service
  pr-clock-check.service pr-clock-check.timer
  pr-health.service pr-health.timer
  pr-backup.service pr-backup.timer
  pr-rotate.service pr-rotate.timer
)
if [[ "$DRY_RUN" == "1" || -d /run/systemd/system ]]; then
  run systemctl disable --now "${units[@]}" || true
fi
for unit in "${units[@]}"; do
  run rm -f "/etc/systemd/system/$unit"
done
if [[ "$DRY_RUN" != "1" && -d /run/systemd/system ]]; then
  systemctl daemon-reload || true
fi
if [[ -f /etc/chrony/chrony.conf ]]; then
  if [[ "$DRY_RUN" == "1" ]]; then
    echo "dry-run: remove prediction-research.conf include from chrony.conf"
  else
    sed -i '/prediction-research.conf/d' /etc/chrony/chrony.conf
    rm -f /etc/chrony/prediction-research.conf
    systemctl restart chrony || true
  fi
fi
if [[ "$PURGE" == "1" ]]; then
  run rm -rf /opt/prediction-research /var/lib/prediction-research /etc/prediction-research
  run userdel pr || true
  echo "purged code, data, env, and user pr"
else
  echo "units removed. Data is still in /var/lib/prediction-research and code in /opt/prediction-research."
  echo "Re-run with --purge to delete them."
fi
