"""Trades-only, trade-through fill simulation for one resting NO bid per market (pre-registration section 4).

Rules, quoted from the pre-registration and applied exactly:

  entry          : the market's own settled close_time minus 25 hours
  quote          : q = 1 - yes_price of the last trade at or before the entry timestamp; skip if there is none
  band           : entry YES price 1 - q in [0.10, 0.90] inclusive
  fill cutoff    : close_time minus 2 hours; a trade at or after it never fills
  order          : buy 1 NO contract at q, resting, no re-quote
  fill           : any trade after entry and before the cutoff with taker side yes and YES price strictly above
                   1 - q fills the order in full at q. Prints exactly at 1 - q do not count.

No settlement value is read or needed here. Prices are exact integers in micro-dollars so "strictly above"
never depends on float rounding.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from .config import BAND_HI_MICRO, BAND_LO_MICRO, ENTRY_OFFSET, FILL_CUTOFF_OFFSET, MICRO

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
US = timedelta(microseconds=1)


def parse_ts_us(s: str) -> int:
    """ISO 8601 timestamp (Kalshi uses a Z suffix and up to microseconds) to integer microseconds since epoch."""
    d = datetime.fromisoformat(s)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return (d - EPOCH) // US


def dollars_to_micro(x: str | float | int) -> int:
    return int((Decimal(str(x)) * MICRO).to_integral_value())


@dataclass(frozen=True)
class Trade:
    trade_id: str
    ts_us: int
    yes_micro: int
    count: str
    taker_yes: bool
    block: bool


def parse_trade(raw: dict) -> Trade:
    """Raw API trade to Trade. Uses taker_outcome_side, falls back to the deprecated taker_side."""
    side = raw.get("taker_outcome_side") or raw.get("taker_side")
    if side not in ("yes", "no"):
        raise ValueError(f"trade {raw.get('trade_id')}: no usable taker side")
    return Trade(trade_id=raw["trade_id"], ts_us=parse_ts_us(raw["created_time"]),
                 yes_micro=dollars_to_micro(raw["yes_price_dollars"]), count=str(raw.get("count_fp", "")),
                 taker_yes=side == "yes", block=bool(raw.get("is_block_trade", False)))


@dataclass(frozen=True)
class Fill:
    ticker: str
    status: str                 # placed_filled, placed_unfilled, no_entry_trade, out_of_band, no_close_time
    entry_us: int | None = None
    cutoff_us: int | None = None
    y0_micro: int | None = None  # entry YES price proxy = last trade's YES price
    q_micro: int | None = None   # our NO bid = 1 - y0
    entry_trade_id: str | None = None
    entry_age_s: float | None = None   # how stale the proxy quote is
    n_trades_seen: int = 0
    n_trade_through: int = 0
    fill_us: int | None = None
    fill_trade_id: str | None = None
    ties_at_entry: int = 0       # trades sharing the quote trade's timestamp or sitting exactly at entry

    def row(self) -> dict:
        return asdict(self)


def simulate_market(ticker: str, trades: list[Trade], close_us: int | None, block_trades: str) -> Fill:
    """block_trades is 'include' or 'exclude' (open question, config.block_trades)."""
    if block_trades not in ("include", "exclude"):
        raise ValueError("block_trades must be 'include' or 'exclude'")
    if close_us is None:
        return Fill(ticker, "no_close_time")
    entry = close_us - ENTRY_OFFSET // US
    cutoff = close_us - FILL_CUTOFF_OFFSET // US
    ts = sorted((t for t in trades if block_trades == "include" or not t.block), key=lambda t: (t.ts_us, t.trade_id))
    prior = [t for t in ts if t.ts_us <= entry]
    if not prior:
        return Fill(ticker, "no_entry_trade", entry, cutoff, n_trades_seen=len(ts))
    last = prior[-1]
    ties = sum(1 for t in prior if t.ts_us == last.ts_us) - 1 + sum(1 for t in ts if t.ts_us == entry and t is not last)
    y0 = last.yes_micro
    base = dict(entry_us=entry, cutoff_us=cutoff, y0_micro=y0, q_micro=MICRO - y0, entry_trade_id=last.trade_id,
                entry_age_s=(entry - last.ts_us) / 1e6, n_trades_seen=len(ts), ties_at_entry=ties)
    if not BAND_LO_MICRO <= y0 <= BAND_HI_MICRO:
        return Fill(ticker, "out_of_band", **base)
    through = [t for t in ts if entry < t.ts_us < cutoff and t.taker_yes and t.yes_micro > y0]
    if not through:
        return Fill(ticker, "placed_unfilled", **base)
    first = through[0]
    return Fill(ticker, "placed_filled", **base, n_trade_through=len(through), fill_us=first.ts_us,
                fill_trade_id=first.trade_id)
