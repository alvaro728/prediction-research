"""Assemble one versioned H18 snapshot from Kalshi books and an optional FedWatch pull."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from prlib.book import Book
from prlib.fees import CENT, fee_per_contract, series_multipliers
from prlib.kalshi import f

from h18 import SCHEMA_VERSION, SERIES
from h18.outcomes import OUTCOMES, decision_probabilities, outcome_key, year_month

THRESHOLD_RULE = (
    "Primary hurdle: abs(book mid - FedWatch probability) <= maker fee per "
    "contract + half the spread. The maker fee uses prlib.fees at 100 contracts "
    "with cent rounding, which is the repo's fee convention. "
    "inside_maker_and_taker_fee_and_half_spread adds the taker fee as well, "
    "in case 'combined fees' is read as maker plus taker. "
    "The check uses the order book, and only the next meeting: FedWatch "
    "probabilities are target-rate levels, while KXFEDDECISION pays the change "
    "at that meeting. Later meetings are stored and not compared."
)


def quote_block(market: dict) -> dict:
    keys = (
        "yes_bid_dollars", "yes_ask_dollars", "yes_bid_size_fp", "yes_ask_size_fp",
        "last_price_dollars", "volume_fp", "volume_24h_fp", "open_interest_fp",
        "previous_yes_bid_dollars", "previous_yes_ask_dollars",
    )
    return {k: market.get(k) for k in keys}


def book_block(ob: dict | None) -> dict:
    ob = ob or {}
    book = Book.from_api(ob)
    bid = book.best_bid("yes")
    ask = book.best_ask("yes")
    return {
        "yes_dollars": _levels(ob.get("yes_dollars", ob.get("yes_dollars_fp"))),
        "no_dollars": _levels(ob.get("no_dollars", ob.get("no_dollars_fp"))),
        "best_yes_bid": bid[0] if bid else None,
        "best_yes_bid_size": bid[1] if bid else None,
        "best_yes_ask": ask[0] if ask else None,
        "best_yes_ask_size": ask[1] if ask else None,
        "n_yes_levels": len(book.yes_bids),
        "n_no_levels": len(book.no_bids),
    }


def _levels(raw) -> list:
    if not isinstance(raw, list):
        return []
    return [list(lv) if isinstance(lv, (list, tuple)) else lv for lv in raw]


def market_row(market: dict, ob: dict | None, book_error: str | None, book_received_at_ns: int | None) -> dict:
    ticker = market.get("ticker")
    ym = year_month(market.get("event_ticker")) or year_month(ticker)
    book = None if book_error else book_block(ob)
    quoted_bid = f(market.get("yes_bid_dollars"), default=0.0)
    quoted_ask = f(market.get("yes_ask_dollars"), default=0.0)
    flags = []
    if book and book["n_yes_levels"] == 0 and book["n_no_levels"] == 0 and quoted_bid > 0 and quoted_ask > 0:
        flags.append("empty_book_with_quotes")
    return {
        "ticker": ticker,
        "event_ticker": market.get("event_ticker"),
        "title": market.get("title"),
        "yes_sub_title": market.get("yes_sub_title"),
        "outcome": outcome_key(market.get("custom_strike"), market.get("yes_sub_title")),
        "year_month": list(ym) if ym else None,
        "status": market.get("status"),
        "close_time": market.get("close_time"),
        "expected_expiration_time": market.get("expected_expiration_time"),
        "open_time": market.get("open_time"),
        "rules_primary": market.get("rules_primary"),
        "price_level_structure": market.get("price_level_structure"),
        "custom_strike": market.get("custom_strike"),
        "quote": quote_block(market),
        "book": book,
        "book_error": book_error,
        "book_received_at_ns": book_received_at_ns,
        "book_received_at": _iso(book_received_at_ns),
        "quality_flags": flags,
    }


def build_document(markets: list[dict], series: dict | None, fedwatch: dict, target: dict,
                   snap_ns: int, series_error: str | None = None) -> dict:
    fees = _fees(series)
    snap_day = dt.datetime.fromtimestamp(snap_ns / 1e9, dt.timezone.utc).date()
    comparison = _comparison(markets, fees, fedwatch, target, snap_day)
    books_ok = sum(1 for m in markets if m.get("book") and not m.get("book_error"))
    return {
        "schema_version": SCHEMA_VERSION,
        "hypothesis": "H18",
        "series_ticker": SERIES,
        "snap_ts_ns": snap_ns,
        "snap_ts": _iso(snap_ns),
        "fees": fees,
        "series_error": series_error,
        "threshold_rule": THRESHOLD_RULE,
        "markets": markets,
        "fedwatch": fedwatch,
        "target_range": target,
        "comparison": comparison,
        "summary": {
            "markets": len(markets),
            "events": len({m.get("event_ticker") for m in markets}),
            "books_ok": books_ok,
            "book_errors": sum(1 for m in markets if m.get("book_error")),
            "checks": len(comparison["checks"]),
            "checks_inside_maker_fee_and_half_spread": sum(
                1 for c in comparison["checks"] if c.get("inside_maker_fee_and_half_spread")
            ),
            "fedwatch_available": bool(fedwatch.get("available")),
        },
    }


def write_snapshot(doc: dict, out: Path, when: dt.datetime) -> Path:
    day = out / "h18" / when.strftime("%Y-%m-%d")
    day.mkdir(parents=True, exist_ok=True)
    path = day / f"snapshot_{when.strftime('%H%M%S')}.json"
    if path.exists():
        path = day / f"snapshot_{when.strftime('%H%M%S')}_{when.microsecond:06d}.json"
    path.write_text(json.dumps(doc, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    return path


def _fees(series: dict | None) -> dict | None:
    if not series:
        return None
    taker, maker = series_multipliers(series)
    return {
        "fee_type": series.get("fee_type"),
        "fee_multiplier": series.get("fee_multiplier"),
        "taker_multiplier": taker,
        "maker_multiplier": maker,
    }


def _comparison(markets, fees, fedwatch, target, snap_day: dt.date) -> dict:
    base = {
        "scope": "next_meeting_only",
        "reason": (
            "FedWatch range probabilities are the target level at a meeting. "
            "KXFEDDECISION pays the change at that meeting. The current target "
            "is the rate going into the next meeting only, so later meetings are "
            "recorded and not turned into a decision probability."
        ),
        "next_meeting_dt": None,
        "decision_probabilities": None,
        "checks": [],
    }
    if not fedwatch.get("available"):
        base["skipped"] = "fedwatch_unavailable"
        return base
    upcoming = [
        m for m in fedwatch.get("meetings") or []
        if m.get("ranges") and m.get("meeting_dt") and dt.date.fromisoformat(m["meeting_dt"]) >= snap_day
    ]
    if not upcoming:
        base["skipped"] = "no_upcoming_meeting"
        return base
    meeting = upcoming[0]
    base["next_meeting_dt"] = meeting["meeting_dt"]
    if not target.get("available"):
        base["skipped"] = "target_range_unavailable"
        return base
    probs = decision_probabilities(target["lower_bp"], target["upper_bp"], meeting["ranges"])
    if not probs:
        base["skipped"] = "target_range_invalid"
        return base
    base["decision_probabilities"] = probs
    y, mo = int(meeting["meeting_dt"][:4]), int(meeting["meeting_dt"][5:7])
    if not fees:
        base["skipped"] = "unknown_fee"
        return base
    total_p = sum(probs[k] for k in OUTCOMES) + probs["unmatched_probability"]
    flags = []
    if abs(total_p - 1) > 0.02:
        flags.append("probability_sum_off")
    if probs["unmatched_probability"] > 0.01:
        flags.append("unmatched_ranges")
    as_of = target.get("upper_as_of") or target.get("lower_as_of")
    if as_of:
        age = (snap_day - dt.date.fromisoformat(as_of)).days
        if age > 5:
            flags.append("stale_target")
    base["quality_flags"] = flags
    base["probability_sum"] = round(total_p, 6)
    for row in markets:
        if tuple(row.get("year_month") or ()) != (y, mo):
            continue
        base["checks"].append(_check(row, probs, fees, meeting["meeting_dt"], flags))
    return base


def _check(row: dict, probs: dict, fees: dict, meeting_dt: str, meeting_flags: list[str]) -> dict:
    outcome = row.get("outcome")
    book = row.get("book") or {}
    bid, ask = book.get("best_yes_bid"), book.get("best_yes_ask")
    flags = list(meeting_flags)
    if row.get("book_error"):
        flags.append("book_error")
    prob = probs.get(outcome) if outcome in OUTCOMES else None
    rec = {
        "ticker": row.get("ticker"),
        "event_ticker": row.get("event_ticker"),
        "outcome": outcome,
        "meeting_dt": meeting_dt,
        "fedwatch_probability": prob,
        "yes_bid": bid,
        "yes_ask": ask,
        "comparable": False,
        "quality_flags": flags,
    }
    if outcome not in OUTCOMES or prob is None:
        flags.append("unknown_outcome")
        rec["quality_flags"] = flags
        return rec
    if bid is None or ask is None or bid <= 0 or ask <= 0 or bid > 1 or ask > 1:
        flags.append("not_two_sided")
        rec["quality_flags"] = flags
        return rec
    if ask < bid:
        flags.append("crossed_book")
        rec["quality_flags"] = flags
        return rec
    mid = (bid + ask) / 2
    half = (ask - bid) / 2
    if ask == bid:
        flags.append("locked_book")
    maker_fee = fee_per_contract(mid, maker=True, multiplier=fees["maker_multiplier"], precision=CENT)
    taker_fee = fee_per_contract(mid, maker=False, multiplier=fees["taker_multiplier"], precision=CENT)
    gap = abs(mid - prob)
    maker_hurdle = maker_fee + half
    both_hurdle = maker_fee + taker_fee + half
    rec.update({
        "comparable": True,
        "kalshi_mid": round(mid, 6),
        "half_spread": round(half, 6),
        "maker_fee_per_contract": maker_fee,
        "taker_fee_per_contract": taker_fee,
        "gap": round(gap, 6),
        "threshold_maker_fee_and_half_spread": round(maker_hurdle, 6),
        "inside_maker_fee_and_half_spread": gap <= maker_hurdle + 1e-9,
        "inside_maker_and_taker_fee_and_half_spread": gap <= both_hurdle + 1e-9,
        "quality_flags": flags,
        "price_source": "order_book",
    })
    return rec


def _iso(ns: int | None) -> str | None:
    if ns is None:
        return None
    return dt.datetime.fromtimestamp(ns / 1e9, dt.timezone.utc).isoformat()
