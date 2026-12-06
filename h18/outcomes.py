"""Map KXFEDDECISION contracts and FedWatch target ranges.

FedWatch publishes the probability of each target-rate *level* on a meeting
date. A KXFEDDECISION contract pays the *change* at that meeting (hike 25,
hike more than 25, hold, cut 25, cut more than 25). Those are the same object
only for the next meeting, where today's target range is the rate going in.
Later meetings need a path from one meeting to the next. This module does not
invent that path.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal, ROUND_HALF_UP

OUTCOMES = ("hold", "hike_25", "hike_gt25", "cut_25", "cut_gt25")

_MONTHS = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}
_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def year_month(ticker: str | None) -> tuple[int, int] | None:
    """Year and month from a ticker token such as 26DEC."""
    for part in str(ticker or "").upper().split("-"):
        if len(part) == 5 and part[:2].isdigit() and part[2:] in _MONTHS:
            return 2000 + int(part[:2]), _MONTHS[part[2:]]
    return None


def meeting_date(value) -> str | None:
    if not isinstance(value, str):
        return None
    m = _DATE.match(value.strip())
    return m.group(1) if m else None


def outcome_key(custom_strike, yes_sub_title: str | None = None) -> str | None:
    """One of OUTCOMES, from the API custom_strike, then the subtitle."""
    cs = custom_strike or {}
    if isinstance(cs, str):
        try:
            cs = json.loads(cs)
        except json.JSONDecodeError:
            cs = {}
    if not isinstance(cs, dict):
        cs = {}
    if "Hike" in cs or "hike" in cs:
        return _move("hike", cs.get("Hike", cs.get("hike")))
    if "Cut" in cs or "cut" in cs:
        return _move("cut", cs.get("Cut", cs.get("cut")))
    title = (yes_sub_title or "").lower()
    if "maintain" in title or "unchanged" in title:
        return "hold"
    if "hike" in title and ">25" in title:
        return "hike_gt25"
    if "cut" in title and ">25" in title:
        return "cut_gt25"
    if "hike" in title and "25" in title:
        return "hike_25"
    if "cut" in title and "25" in title:
        return "cut_25"
    return None


def _move(side: str, raw) -> str | None:
    v = str(raw).strip()
    if side == "hike" and v == "0":
        return "hold"
    if v in {">25", "gt25", "> 25"}:
        return f"{side}_gt25"
    if v == "25":
        return f"{side}_25"
    return None


def to_bp(value) -> int | None:
    """FedWatch lowerRt/upperRt. Integers are already basis points; 3.75 and 4.00 are percent."""
    if value is None or value == "":
        return None
    text = str(value).strip()
    try:
        n = Decimal(text)
    except Exception:
        return None
    if "." in text or "e" in text.lower():
        n = (n * 100).to_integral_value(rounding=ROUND_HALF_UP)
    return int(n)


def to_prob(value) -> float | None:
    """Probability on 0-1. Values above 1 are percent (94.2 -> 0.942)."""
    if value is None or value == "":
        return None
    try:
        n = Decimal(str(value))
    except Exception:
        return None
    if n < 0:
        return None
    if n > 1:
        n = n / Decimal(100)
    if n > 1:
        return None
    return float(round(n, 6))


def decision_probabilities(lower_bp: int, upper_bp: int, ranges: list[dict]) -> dict | None:
    """Bucket target-range probabilities into the five Kalshi decision outcomes.

    Absent buckets are zero: the API omits ranges with no probability. A range
    that is not exactly one step off the current target, or that does not sit
    entirely beyond that step, is counted as unmatched and is not spread across
    buckets.
    """
    step = upper_bp - lower_bp
    if step <= 0:
        return None
    buckets = {k: Decimal(0) for k in OUTCOMES}
    unmatched = Decimal(0)
    for r in ranges:
        lo, hi = r.get("lower_bp"), r.get("upper_bp")
        p = r.get("probability")
        if lo is None or hi is None or p is None:
            continue
        p = Decimal(str(p))
        if lo == lower_bp and hi == upper_bp:
            buckets["hold"] += p
        elif lo == upper_bp and hi == upper_bp + step:
            buckets["hike_25"] += p
        elif lo == lower_bp - step and hi == lower_bp:
            buckets["cut_25"] += p
        elif lo >= upper_bp + step and hi > lo:
            buckets["hike_gt25"] += p
        elif hi <= lower_bp - step and hi > lo:
            buckets["cut_gt25"] += p
        else:
            unmatched += p
    out = {k: float(round(v, 6)) for k, v in buckets.items()}
    out["unmatched_probability"] = float(round(unmatched, 6))
    return out
