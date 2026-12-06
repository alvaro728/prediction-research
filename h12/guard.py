"""Guards that keep the stage 1 holdout closed until the pre-registration is locked.

Two things stay shut before the lock gate: the settlement join (`--unblind`) and the holdout trade pull.
Pre-registration section 10 says holdout R is opened once, after lock, by one run of the frozen script, so
pulling its trades earlier would also open it. The gate needs both:

  1. the clock is at or after 2026-12-11 00:00 America/New_York, and
  2. the git tag prereg-H12-v1 exists (the lock is the merge plus that tag, research/preregistrations/README.md).

The check reads the real clock and the real tag. There is deliberately no environment variable or flag that
skips it. Tests pass `now` and `tag_time` explicitly to the function.
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .config import LOCK_TAG, NY, UNBLIND_NOT_BEFORE


class GateClosed(SystemExit):
    """Raised (as SystemExit code 2) when a guarded step is refused."""

    def __init__(self, message: str) -> None:
        super().__init__(f"REFUSED: {message}")
        self.code = 2


def lock_tag_time(repo: str | Path = ".", tag: str = LOCK_TAG) -> datetime | None:
    """Commit time of the lock tag as an aware datetime, or None if the tag does not exist."""
    try:
        out = subprocess.run(["git", "-C", str(repo), "log", "-1", "--format=%cI", f"refs/tags/{tag}^{{commit}}"],
                             capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    return datetime.fromisoformat(out) if out else None


def check_gate(step: str, now: datetime | None = None, tag_time: datetime | None = None) -> datetime:
    """Return the lock time if the gate is open, else raise GateClosed. `step` names what was refused."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if now < UNBLIND_NOT_BEFORE:
        raise GateClosed(f"{step} is closed before {UNBLIND_NOT_BEFORE.isoformat()} "
                         f"(now {now.astimezone(NY).isoformat(timespec='seconds')}).")
    if tag_time is None:
        raise GateClosed(f"{step} needs the lock tag {LOCK_TAG}; it does not exist in this checkout. "
                         "The pre-registration is not locked.")
    return tag_time


def receipt_path(out_dir: str | Path) -> Path:
    return Path(out_dir) / "unblind_receipt.json"


def check_unblind(unblind: bool, out_dir: str | Path, now: datetime | None = None,
                  tag_time: datetime | None = None, rerun_reason: str | None = None) -> datetime:
    """Full guard for the settlement join. Defaults off; opened at most once unless a reason is logged."""
    if not unblind:
        raise GateClosed("the settlement join is off. Pass --unblind after the lock (2026-12-11 or later).")
    lock = check_gate("the settlement join", now, tag_time)
    rp = receipt_path(out_dir)
    if rp.exists() and not rerun_reason:
        raise GateClosed(f"holdout R was already opened ({rp}). Pre-registration section 10 allows one run. "
                         "A rerun after a bug needs --rerun-reason and is logged in the receipt.")
    return lock


def write_receipt(out_dir: str | Path, entry: dict) -> Path:
    rp = receipt_path(out_dir)
    data = json.loads(rp.read_text()) if rp.exists() else {"runs": []}
    data["runs"].append(entry)
    rp.write_text(json.dumps(data, indent=1, sort_keys=True))
    return rp
