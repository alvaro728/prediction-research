"""Frozen stage 1 constants (pre-registration H12, PR #4 head eef3931) and the run configuration.

Everything in the first block is copied from the pre-registration and must not be tuned.
`Stage1Config` records A2, A3 and A4. `h12/stage1_config.json` sets them to the pre-registration
defaults: block trades excluded, the primary interval over filled events, and calendar weeks by
event date. A5 is resolved: cent rounding decides.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

PREREG = "research/preregistrations/H12.md, PR #4 head eef3931 (7 Dec 2026)"
LOCK_TAG = "prereg-H12-v1"
NY = ZoneInfo("America/New_York")

# Section 2: holdout R starts at event date 7 Oct 2026 (the /historical/cutoff on 6 Dec 2026). Not re-read.
HOLDOUT_START = date(2026, 10, 7)
# The task brief: the settlement join refuses to run before this moment.
UNBLIND_NOT_BEFORE = datetime(2026, 12, 11, 0, 0, tzinfo=NY)

# Section 4 at eef3931. Both offsets are from the event, not from each market's own close_time.
# Entry: the event's latest settled close_time minus 25 hours.
# Fill cutoff: the event's earliest settled close_time minus 2 hours.
# The minus 4 hour cutoff is a sensitivity only and does not decide the stage-1 kill.
ENTRY_OFFSET = timedelta(hours=25)
FILL_CUTOFF_OFFSET = timedelta(hours=2)
SENSITIVITY_CUTOFF_OFFSET = timedelta(hours=4)

# Section 2: entry YES price band, inclusive, in micro-dollars (1e-6 dollars, exact integer arithmetic).
MICRO = 1_000_000
BAND_LO_MICRO = 100_000
BAND_HI_MICRO = 900_000

# Sections 2, 8, 9: ten 10c YES-price buckets, 50% single-event cap.
N_BUCKETS = 10
EVENT_SHARE_MAX = 0.5

# A10 sensitivity only. Same-timestamp order stays trade_id for the kill. This seed shuffles that order
# for a reported check and is not used in the verdict.
TIE_SEED = 7
# Shared rules (research/preregistrations/README.md) and section 8.
BOOT_SEED = 7
N_BOOT = 10_000
MIN_CLUSTERS = 30

KILL_WORDING = "killed, underpowered below ~5c"
SURVIVE_WORDING = "not killed, not passed (stage 2 required before any paper trading)"

CHOICES = {
    "block_trades": ("include", "exclude"),
    "bootstrap_population": ("filled_events", "all_events"),
    "week_basis": ("event_date", "entry_date"),
    "fee_precision": ("cent", "direct"),
}


@dataclass(frozen=True)
class Stage1Config:
    """Choices the pre-registration does not make. None means unresolved."""

    block_trades: str | None = None            # are is_block_trade prints quotes and fills?
    bootstrap_population: str | None = None    # resample events with a fill, or every event in the universe?
    week_basis: str | None = None              # calendar-week sensitivity: week of event date or of entry?
    fee_precision: str | None = None           # only matters if a series ever has a maker multiplier

    def unresolved(self) -> list[str]:
        # A5 (fee_precision) is resolved in PR #4 at eef3931: cent rounding decides,
        # and direct-member rounding is reported beside it. It is not a run blocker.
        return [f.name for f in fields(self) if f.name != "fee_precision" and getattr(self, f.name) is None]

    def require_resolved(self) -> None:
        bad = [k for k, v in asdict(self).items() if v is not None and v not in CHOICES[k]]
        if bad:
            raise ValueError(f"invalid config values for {bad}; allowed: { {k: CHOICES[k] for k in bad} }")
        if self.unresolved():
            raise SystemExit("unresolved pre-registration ambiguities, decide before running: "
                             + ", ".join(f"{k} in {CHOICES[k]}" for k in self.unresolved()))

    @classmethod
    def load(cls, path: str | Path) -> "Stage1Config":
        data = json.loads(Path(path).read_text())
        unknown = set(data) - {f.name for f in fields(cls)}
        if unknown:
            raise ValueError(f"unknown config keys: {sorted(unknown)}")
        return cls(**data)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=1, sort_keys=True)
