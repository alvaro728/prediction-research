"""Trades-only, trade-through fill simulation for one resting NO bid per market (pre-registration section 4).

Rules, quoted from PR #4 head eef3931 and applied exactly:

  entry          : the event's latest settled market close_time minus 25 hours, the same timestamp for every
                   market in the event. A market's own close_time is not the anchor.
  quote          : q = 1 - yes_price of the last trade at or before the entry timestamp. A trade at that exact
                   timestamp can set the quote and cannot fill. Same created_time is ordered by trade_id.
                   Skip the market if it has no trade at or before entry.
  band           : entry YES price 1 - q in [0.10, 0.90] inclusive
  fill cutoff    : the event's earliest settled market close_time minus 2 hours, applied to every market.
                   A trade at or after that cutoff does not fill.
  sensitivity    : the event's earliest settled close_time minus 4 hours, reported only. It does not decide
                   the stage-1 kill.
  order          : buy 1 NO contract at q, resting, no re-quote
  fill           : any trade after entry and before the cutoff with taker_outcome_side = yes and YES price
                   strictly above 1 - q. yes covers a taker who bought YES and a taker who sold NO. Any
                   count_fp above zero, including 0.01, fills the one contract. Prints exactly at 1 - q do not count.

No settlement value is read or needed here. Prices are exact integers in micro-dollars so "strictly above"
never depends on float rounding.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, asdict, replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from .config import (
    BAND_HI_MICRO, BAND_LO_MICRO, ENTRY_OFFSET, FILL_CUTOFF_OFFSET, MICRO, SENSITIVITY_CUTOFF_OFFSET, TIE_SEED,
)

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


def count_above_zero(count: str) -> bool:
    """A9: any count_fp above zero, including 0.01, fills the one contract. Zero and blank do not."""
    try:
        return Decimal(count) > 0
    except Exception:
        return False


def event_anchors(close_us: list[int]) -> dict[str, int]:
    """Section 4 at eef3931, from settled close times only, in integer microseconds.

    Entry is the latest close minus 25 hours. The fill cutoff is the earliest close minus 2 hours.
    The sensitivity cutoff is the earliest close minus 4 hours and does not decide the kill.
    """
    if not close_us:
        raise ValueError("event_anchors needs at least one settled close_time")
    latest, earliest = max(close_us), min(close_us)
    return {
        "entry_us": latest - ENTRY_OFFSET // US,
        "cutoff_us": earliest - FILL_CUTOFF_OFFSET // US,
        "sensitivity_cutoff_us": earliest - SENSITIVITY_CUTOFF_OFFSET // US,
        "latest_close_us": latest,
        "earliest_close_us": earliest,
    }


def parse_trade(raw: dict) -> Trade:
    """Raw API trade to Trade. A9 uses taker_outcome_side and does not read taker_side.

    taker_outcome_side = yes is a taker who bought YES or sold NO. Both hit a resting NO bid.
    """
    side = raw.get("taker_outcome_side")
    if side not in ("yes", "no"):
        raise ValueError(f"trade {raw.get('trade_id')}: taker_outcome_side must be yes or no")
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
    sensitivity_cutoff_us: int | None = None
    sensitivity_status: str | None = None
    sensitivity_n_trade_through: int = 0
    sensitivity_fill_us: int | None = None
    sensitivity_fill_trade_id: str | None = None
    tie_sensitivity_differs: bool = False
    tie_sensitivity_status: str | None = None
    tie_sensitivity_q_micro: int | None = None
    tie_sensitivity_entry_trade_id: str | None = None
    tie_sensitivity_fill_trade_id: str | None = None

    def row(self) -> dict:
        return asdict(self)


def _through(ts: list[Trade], entry: int, cutoff: int, y0: int) -> list[Trade]:
    """Trades after entry and before cutoff that trade through the NO bid. A10: ts == entry cannot fill."""
    return [t for t in ts if entry < t.ts_us < cutoff and t.taker_yes and t.yes_micro > y0 and count_above_zero(t.count)]


def _order_placed(status: str) -> bool:
    return status in ("placed_filled", "placed_unfilled")


def _tie_outcome_differs(primary: Fill, alt: Fill) -> bool:
    """True only when placement, fill, or fill price changes. An unfilled quote change does not."""
    if _order_placed(primary.status) != _order_placed(alt.status):
        return True
    filled_primary = primary.status == "placed_filled"
    filled_alt = alt.status == "placed_filled"
    if filled_primary != filled_alt:
        return True
    return bool(filled_primary and filled_alt and primary.q_micro != alt.q_micro)


def _has_timestamp_tie(trades: list[Trade], block_trades: str) -> bool:
    seen: dict[int, int] = {}
    for t in trades:
        if block_trades == "exclude" and t.block:
            continue
        seen[t.ts_us] = seen.get(t.ts_us, 0) + 1
        if seen[t.ts_us] > 1:
            return True
    return False


def _order_trades(trades: list[Trade], block_trades: str, tie_order: str, tie_seed: int) -> list[Trade]:
    """A10 keeps trade_id order. tie_order='random' is a reported sensitivity and does not decide the kill."""
    kept = [t for t in trades if block_trades == "include" or not t.block]
    if tie_order == "trade_id":
        return sorted(kept, key=lambda t: (t.ts_us, t.trade_id))
    if tie_order != "random":
        raise ValueError("tie_order must be 'trade_id' or 'random'")
    rng = random.Random(tie_seed)
    groups: dict[int, list[Trade]] = {}
    for t in kept:
        groups.setdefault(t.ts_us, []).append(t)
    out: list[Trade] = []
    for ts in sorted(groups):
        # Ascending trade_id, not API order, so the seed-7 permutation is reproducible from stored trades.
        group = sorted(groups[ts], key=lambda t: t.trade_id)
        if len(group) > 1:
            rng.shuffle(group)
        out.extend(group)
    return out


def simulate_market(ticker: str, trades: list[Trade], close_us: int | None = None, block_trades: str | None = None, *,
                    entry_us: int | None = None, cutoff_us: int | None = None,
                    sensitivity_cutoff_us: int | None = None, tie_order: str = "trade_id",
                    tie_seed: int = TIE_SEED, _tie_check: bool = True) -> Fill:
    """block_trades is required: 'exclude' (pre-registration default) or 'include'. There is no include default.

    Pass entry_us and cutoff_us from event_anchors. A single close_us is the one-market case:
    latest and earliest are that close, so the offsets match a market that is alone in its event.
    """
    if block_trades is None:
        raise TypeError("block_trades is required ('exclude' or 'include')")
    fill = _simulate_market_once(ticker, trades, close_us, block_trades, entry_us=entry_us, cutoff_us=cutoff_us,
                                 sensitivity_cutoff_us=sensitivity_cutoff_us, tie_order=tie_order, tie_seed=tie_seed)
    if _tie_check and tie_order == "trade_id" and _has_timestamp_tie(trades, block_trades):
        alt = _simulate_market_once(ticker, trades, close_us, block_trades, entry_us=entry_us, cutoff_us=cutoff_us,
                                    sensitivity_cutoff_us=sensitivity_cutoff_us, tie_order="random", tie_seed=tie_seed)
        # Differs only when the shuffle changes whether an order is placed, whether it fills, or the fill price.
        # A quote change that leaves the order unfilled does not count.
        fill = replace(fill, tie_sensitivity_differs=_tie_outcome_differs(fill, alt),
                       tie_sensitivity_status=alt.status, tie_sensitivity_q_micro=alt.q_micro,
                       tie_sensitivity_entry_trade_id=alt.entry_trade_id,
                       tie_sensitivity_fill_trade_id=alt.fill_trade_id)
    return fill


def _simulate_market_once(ticker: str, trades: list[Trade], close_us: int | None, block_trades: str, *,
                          entry_us: int | None, cutoff_us: int | None, sensitivity_cutoff_us: int | None,
                          tie_order: str, tie_seed: int) -> Fill:
    if block_trades not in ("include", "exclude"):
        raise ValueError("block_trades must be 'include' or 'exclude'")
    if entry_us is None or cutoff_us is None:
        if close_us is None:
            return Fill(ticker, "no_close_time")
        anchors = event_anchors([close_us])
        entry_us = anchors["entry_us"] if entry_us is None else entry_us
        cutoff_us = anchors["cutoff_us"] if cutoff_us is None else cutoff_us
        if sensitivity_cutoff_us is None:
            sensitivity_cutoff_us = anchors["sensitivity_cutoff_us"]
    entry, cutoff = int(entry_us), int(cutoff_us)
    sens_cut = int(sensitivity_cutoff_us) if sensitivity_cutoff_us is not None else None
    ts = _order_trades(trades, block_trades, tie_order, tie_seed)
    # A10: last trade at or before entry sets the quote. Same timestamp is trade_id order, so prior[-1] wins.
    prior = [t for t in ts if t.ts_us <= entry]
    if not prior:
        return Fill(ticker, "no_entry_trade", entry, cutoff, n_trades_seen=len(ts), sensitivity_cutoff_us=sens_cut,
                    sensitivity_status="no_entry_trade")
    last = prior[-1]
    ties = sum(1 for t in prior if t.ts_us == last.ts_us) - 1 + sum(1 for t in ts if t.ts_us == entry and t is not last)
    y0 = last.yes_micro
    base = dict(entry_us=entry, cutoff_us=cutoff, y0_micro=y0, q_micro=MICRO - y0, entry_trade_id=last.trade_id,
                entry_age_s=(entry - last.ts_us) / 1e6, n_trades_seen=len(ts), ties_at_entry=ties,
                sensitivity_cutoff_us=sens_cut)
    if not BAND_LO_MICRO <= y0 <= BAND_HI_MICRO:
        return Fill(ticker, "out_of_band", **base, sensitivity_status="out_of_band")
    through = _through(ts, entry, cutoff, y0)
    sens = _through(ts, entry, sens_cut, y0) if sens_cut is not None else []
    sens_kw = dict(sensitivity_status="placed_unfilled", sensitivity_n_trade_through=len(sens))
    if sens:
        sens_kw = dict(sensitivity_status="placed_filled", sensitivity_n_trade_through=len(sens),
                       sensitivity_fill_us=sens[0].ts_us, sensitivity_fill_trade_id=sens[0].trade_id)
    if not through:
        return Fill(ticker, "placed_unfilled", **base, **sens_kw)
    first = through[0]
    return Fill(ticker, "placed_filled", **base, n_trade_through=len(through), fill_us=first.ts_us,
                fill_trade_id=first.trade_id, **sens_kw)
