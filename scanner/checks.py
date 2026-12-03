"""Logic-conflict checks for H4 (sum-to-one) and H5 (nested thresholds).

All checks use top-of-book quotes from the markets listing (yes_bid/yes_ask
and their sizes), take every leg as a taker, and charge the taker fee on each
leg. A flag is a candidate, not a trade: confirm against the full book,
the rules text and fee overrides before believing it.

H4, mutually exclusive events (event.mutually_exclusive == True)
  A. Buy every NO. At most one outcome is YES, so at least N-1 NO legs pay.
     Cost = sum(1 - yes_bid_i) = N - sum(yes_bid_i). Guaranteed profit when
     sum(yes_bid) - 1 > fees. Safe even if the set is not exhaustive.
  B. Buy every YES. Pays $1 only if exactly one outcome happens, so it needs
     the set to be exhaustive (no "none of these" path). Cost = sum(yes_ask).
     Flagged separately because exhaustiveness must be checked by hand.

H5, nested thresholds inside one event (same strike_type, different strike)
  For "greater"/"greater_or_equal": P(above high) <= P(above low).
  Violation when yes_bid(high) > yes_ask(low): buy YES low at its ask and
  buy NO high at 1 - yes_bid(high). Every outcome pays at least $1.
  For "less"/"less_or_equal" the ordering flips. Ladders are grouped by the
  market's custom_strike (team, player, city), so "Cincinnati by 17.5" is
  only compared with other Cincinnati spreads, and only within one close time.
  Range buckets (both floor and cap set) are left to the H4 checks.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from prlib.fees import taker_fee
from prlib.kalshi import f

FEE_PRECISION = 0.0001  # direct-member rounding; set to 0.01 for broker accounts


@dataclass
class Flag:
    kind: str                 # H4A_all_no, H4B_all_yes, H5_nested
    event_ticker: str
    title: str
    edge_per_set: float       # dollars per 1 contract of each leg, after fees
    max_sets: float           # limited by the thinnest leg at top of book
    legs: list[dict] = field(default_factory=list)
    note: str = ""

    @property
    def dollars(self) -> float:
        return self.edge_per_set * self.max_sets


def _q(m: dict) -> dict:
    return {
        "ticker": m["ticker"],
        "yes_bid": f(m.get("yes_bid_dollars")),
        "yes_ask": f(m.get("yes_ask_dollars")),
        "bid_size": f(m.get("yes_bid_size_fp")),
        "ask_size": f(m.get("yes_ask_size_fp")),
        "strike": _threshold(m),
        "strike_type": m.get("strike_type"),
        "status": m.get("status"),
        # custom_strike names the underlying (team, player, city...). Contracts on
        # different underlyings are not nested even if they share an event.
        "underlying": json.dumps(m.get("custom_strike") or {}, sort_keys=True),
        "close_time": m.get("close_time"),
    }


def _threshold(m: dict):
    """The strike if this market is a one-sided threshold, else None.

    "greater" thresholds have only floor_strike; "less" thresholds have only
    cap_strike. Markets with both set are range buckets ("exactly 4"), even
    when strike_type says "less", so they are not part of a nested ladder.
    """
    st, lo, hi = m.get("strike_type"), m.get("floor_strike"), m.get("cap_strike")
    if st in ("greater", "greater_or_equal") and lo is not None and hi is None:
        return lo
    if st in ("less", "less_or_equal") and hi is not None and lo is None:
        return hi
    return None


def _fee(price: float, contracts: float, mult: float) -> float:
    c = max(1.0, contracts)
    return taker_fee(price, c, mult, FEE_PRECISION) / c


def check_event(ev: dict, taker_mult: float = 1.0, min_edge: float = 0.0) -> list[Flag]:
    ms = [m for m in ev.get("markets") or [] if m.get("status") in ("active", "open")]
    qs = [_q(m) for m in ms]
    flags: list[Flag] = []
    title = ev.get("title", "")
    et = ev.get("event_ticker", "")

    if ev.get("mutually_exclusive") and len(qs) >= 2:
        # A: buy all NO, needs a live YES bid on every leg (NO ask = 1 - yes_bid)
        if all(q["yes_bid"] > 0 and q["bid_size"] > 0 for q in qs):
            size = min(q["bid_size"] for q in qs)
            fees = sum(_fee(1 - q["yes_bid"], size, taker_mult) for q in qs)
            edge = sum(q["yes_bid"] for q in qs) - 1 - fees
            if edge > min_edge:
                flags.append(Flag("H4A_all_no", et, title, edge, size,
                                  [{"ticker": q["ticker"], "buy": "no", "price": round(1 - q["yes_bid"], 4)} for q in qs]))
        # B: buy all YES, conditional on exhaustiveness
        if all(0 < q["yes_ask"] < 1 and q["ask_size"] > 0 for q in qs):
            size = min(q["ask_size"] for q in qs)
            fees = sum(_fee(q["yes_ask"], size, taker_mult) for q in qs)
            edge = 1 - sum(q["yes_ask"] for q in qs) - fees
            if edge > min_edge:
                flags.append(Flag("H4B_all_yes", et, title, edge, size,
                                  [{"ticker": q["ticker"], "buy": "yes", "price": q["yes_ask"]} for q in qs],
                                  note="only riskless if the outcome set is exhaustive; read the rules"))

    # H5: nested thresholds
    ladders: dict[tuple, list[dict]] = {}
    for q in qs:
        if q["strike"] is None:
            continue
        if q["strike_type"] in ("greater", "greater_or_equal"):
            ladders.setdefault((True, q["underlying"], q["close_time"]), []).append(q)
        elif q["strike_type"] in ("less", "less_or_equal"):
            ladders.setdefault((False, q["underlying"], q["close_time"]), []).append(q)
    for (up, _u, _c), ladder in ladders.items():
        ladder.sort(key=lambda q: float(q["strike"]))
        for i, lo in enumerate(ladder):
            for hi in ladder[i + 1:]:
                if float(hi["strike"]) <= float(lo["strike"]):
                    continue
                # `loose` is the contract that must be at least as likely as `tight`
                loose, tight = (lo, hi) if up else (hi, lo)
                if not (0 < loose["yes_ask"] < 1 and tight["yes_bid"] > 0):
                    continue
                if tight["yes_bid"] <= loose["yes_ask"]:
                    continue
                size = min(loose["ask_size"], tight["bid_size"])
                if size <= 0:
                    continue
                no_price = 1 - tight["yes_bid"]
                fees = _fee(loose["yes_ask"], size, taker_mult) + _fee(no_price, size, taker_mult)
                edge = tight["yes_bid"] - loose["yes_ask"] - fees
                if edge > min_edge:
                    flags.append(Flag("H5_nested", et, title, edge, size, [
                        {"ticker": loose["ticker"], "buy": "yes", "price": loose["yes_ask"], "strike": loose["strike"]},
                        {"ticker": tight["ticker"], "buy": "no", "price": round(no_price, 4), "strike": tight["strike"]},
                    ]))
    return flags
