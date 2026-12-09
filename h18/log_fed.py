#!/usr/bin/env python3
"""H18 daily logger: Kalshi KXFEDDECISION vs CME FedWatch-style probabilities.

Read-only research. Uses Kalshi's public market-data API (no auth, no orders)
and public NY Fed + Yahoo Finance endpoints. Never prints or loads API keys.

On each run, appends one row per open KXFEDDECISION market to
data/h18/fed_log.csv and data/h18/fed_log.parquet.

FedWatch source status (tested 2026-12-06):
  - Official CME FedWatch API (markets.api.cmegroup.com/fedwatch/v1) returns 401
    without a paid OAuth entitlement (~$25/mo EOD).
  - cmegroup.com pages, CmeWS settlement/quotes endpoints, and FTP settle files
    return 403 from this host ("IP address is blocked due to suspected web
    scraping"). We do not try to evade that block.
  - Probabilities logged here are therefore *derived* from 30-Day Federal Funds
    futures (Yahoo Finance delayed quotes, symbols ZQ{M}{YY}.CBT) plus the
    latest official EFFR and target range from the NY Fed, using CME's published
    FedWatch day-count / bootstrap / convolution methodology. They are not
    official CME FedWatch Tool or API prints. If either public feed fails,
    Kalshi rows are still written and FedWatch columns are left missing
    (never invented).

Chain-continuity fix (2026-12-09, PRD-12): a meeting stays in the FedWatch
chain until EFFR reflects its decision. Kalshi finalizes a meeting's markets at
the announcement, so on meeting day the open-event list no longer contains it;
seeding the next meeting from EFFR (still pre-decision) then folds the
decision into the next meeting. Rule: a past meeting is kept while
meeting_date >= EFFR effective_date (EFFR for date D is published D+1 and the
new target takes effect D+1, so D itself is still pre-decision). Past meetings
come from finalized/closed KXFEDDECISION events plus a known calendar. Only
*open* markets are logged. Fallback seed: implied rate of the dropped meeting's
month contract. The method is recorded per run in data/h18/fed_chain_log.csv
and last_run.json (the main CSV schema is left untouched).

Usage:
  cd /workspace/prediction-research
  venv/bin/python h18/log_fed.py             # normal run (appends)
  venv/bin/python h18/log_fed.py --dry-run   # live data, appends nothing
"""
from __future__ import annotations

import argparse
import calendar
import csv
import hashlib
import json
import logging
import math
import sys
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ET = ZoneInfo("America/New_York")
UTC = timezone.utc

SERIES = "KXFEDDECISION"
DATA_DIR = ROOT / "data" / "h18"
CSV_PATH = DATA_DIR / "fed_log.csv"
PARQUET_PATH = DATA_DIR / "fed_log.parquet"
SUMMARY_PATH = DATA_DIR / "last_run.json"
CHAIN_LOG_PATH = DATA_DIR / "fed_chain_log.csv"
DRY_RUN_DIR = DATA_DIR / "dry_run"

# FOMC announcement dates (ET calendar date), from Kalshi KXFEDDECISION
# strike_date values fetched 2026-12-09 (settled 2026 events + open 2027 events).
# Used only as a secondary source for meetings that Kalshi no longer lists as open.
KNOWN_MEETING_CALENDAR = [
    "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29",
    "2026-09-16", "2026-10-28", "2026-12-09",
    "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28",
    "2027-09-15", "2027-10-27", "2027-12-08", "2028-01-26",
]

# CME 30-Day Fed Funds futures month codes.
MONTH_CODE = {
    1: "F", 2: "G", 3: "H", 4: "J", 5: "K", 6: "M",
    7: "N", 8: "Q", 9: "U", 10: "V", 11: "X", 12: "Z",
}

NYFED_EFFR_URL = (
    "https://markets.newyorkfed.org/read"
    "?productCode=50&eventCodes=500&limit=5&startPosition=0"
    "&sort=postDt:-1&format=json"
)
YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=10d"
YAHOO_UA = "prediction-research/0.1 (read-only research; H18 FedWatch logger)"

# Optional: if the user later entitles the official API, set CME_FEDWATCH_TOKEN
# in the environment. The token is never printed.
CME_OFFICIAL_FORECASTS = "https://markets.api.cmegroup.com/fedwatch/v1/forecasts"

log = logging.getLogger("h18")


# ---------------------------------------------------------------------------
# Kalshi client (reuse prlib if present, else this workbench's public client)
# ---------------------------------------------------------------------------
def make_kalshi_client() -> tuple[str, Any]:
    try:
        from prlib.kalshi import Kalshi  # type: ignore

        return "prlib.kalshi.Kalshi", Kalshi()
    except ImportError:
        from kalshi.client import KalshiPublicClient

        return "kalshi.client.KalshiPublicClient", KalshiPublicClient(rate=4.0)


def iter_events(client: Any, **params: Any) -> Iterator[dict]:
    ev = client.events(**params)
    return ev if hasattr(ev, "__iter__") else iter(ev)


def to_float(x: Any, default: float | None = None) -> float | None:
    if x is None or x == "":
        return default
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Outcome mapping
# ---------------------------------------------------------------------------
def parse_outcome(market: dict) -> dict:
    """Map a Kalshi custom_strike to a cut/hold/hike bucket."""
    strike = market.get("custom_strike") or {}
    if not isinstance(strike, dict):
        strike = {}
    subtitle = (
        market.get("yes_sub_title")
        or market.get("subtitle")
        or market.get("title")
        or ""
    )
    if "Cut" in strike:
        raw = str(strike["Cut"]).strip()
        if raw.startswith(">"):
            return {
                "outcome": "Cut >25bps",
                "outcome_side": "cut",
                "outcome_bps": -50,  # stand-in for the <=-50bp tail
                "outcome_steps": None,  # filled as n <= -2
                "tail": "cut_gt_25",
            }
        bps = int(float(raw))
        return {
            "outcome": f"Cut {bps}bps",
            "outcome_side": "cut",
            "outcome_bps": -bps,
            "outcome_steps": -bps // 25,
            "tail": None,
        }
    if "Hike" in strike:
        raw = str(strike["Hike"]).strip()
        if raw.startswith(">"):
            return {
                "outcome": "Hike >25bps",
                "outcome_side": "hike",
                "outcome_bps": 50,
                "outcome_steps": None,
                "tail": "hike_gt_25",
            }
        bps = int(float(raw))
        if bps == 0:
            return {
                "outcome": "Hold",
                "outcome_side": "hold",
                "outcome_bps": 0,
                "outcome_steps": 0,
                "tail": None,
            }
        return {
            "outcome": f"Hike {bps}bps",
            "outcome_side": "hike",
            "outcome_bps": bps,
            "outcome_steps": bps // 25,
            "tail": None,
        }
    return {
        "outcome": subtitle or "unknown",
        "outcome_side": "unknown",
        "outcome_bps": None,
        "outcome_steps": None,
        "tail": None,
    }


def meeting_date_from_event(event: dict) -> date | None:
    raw = event.get("strike_date") or ""
    if raw:
        try:
            # strike_date is an announcement timestamp (e.g. 2026-12-09T19:00:00Z
            # = 2pm ET). Convert to ET and take the calendar date.
            dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            return dt.astimezone(ET).date()
        except (TypeError, ValueError):
            pass
    return None


# ---------------------------------------------------------------------------
# NY Fed (official EFFR + target range)
# ---------------------------------------------------------------------------
def fetch_nyfed_effr(session: requests.Session) -> dict:
    r = session.get(NYFED_EFFR_URL, timeout=20)
    r.raise_for_status()
    rows = (r.json() or {}).get("refRates") or []
    if not rows:
        raise RuntimeError("NY Fed EFFR feed returned no rows")
    row = rows[0]
    effr = to_float(row.get("percentRate"))
    lo = to_float(row.get("targetRateFrom"))
    hi = to_float(row.get("targetRateTo"))
    if effr is None or lo is None or hi is None:
        raise RuntimeError(f"NY Fed EFFR row missing fields: {row}")
    return {
        "effr": effr,
        "target_low": lo,
        "target_high": hi,
        "effective_date": str(row.get("effectiveDate") or ""),
        "source": "NY Fed Markets Data (productCode=50, eventCodes=500, EFFR)",
        "url": NYFED_EFFR_URL,
        "raw": row,
    }


# ---------------------------------------------------------------------------
# Yahoo 30-Day Fed Funds futures (delayed)
# ---------------------------------------------------------------------------
def zq_symbol(year: int, month: int) -> str:
    return f"ZQ{MONTH_CODE[month]}{year % 100:02d}.CBT"


def fetch_yahoo_zq(session: requests.Session, symbol: str) -> dict | None:
    url = YAHOO_CHART.format(symbol=symbol)
    r = session.get(url, timeout=20)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    result = (r.json() or {}).get("chart", {}).get("result") or []
    if not result:
        return None
    meta = result[0].get("meta") or {}
    price = to_float(meta.get("regularMarketPrice"))
    ts = meta.get("regularMarketTime")
    quote_ts = datetime.fromtimestamp(int(ts), tz=UTC) if ts else None
    # last daily close as a fallback / settlement proxy
    closes = ((result[0].get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    last_close = None
    for c in reversed(closes):
        if c is not None:
            last_close = float(c)
            break
    if price is None:
        price = last_close
    if price is None:
        return None
    return {
        "symbol": symbol,
        "price": price,
        "last_close": last_close,
        "quote_ts_utc": quote_ts,
        "short_name": meta.get("shortName"),
        "implied_avg_rate": 100.0 - price,
    }


def fetch_zq_curve(session: requests.Session, start: date, end: date) -> dict[str, dict]:
    """Fetch ZQ contracts covering start..end inclusive, plus one trailing month."""
    y, m = start.year, start.month
    end_y, end_m = end.year, end.month
    # one extra month after the last meeting, for a possible no-meeting anchor
    if end_m == 12:
        end_y, end_m = end_y + 1, 1
    else:
        end_m += 1
    out: dict[str, dict] = {}
    while (y, m) <= (end_y, end_m):
        sym = zq_symbol(y, m)
        try:
            got = fetch_yahoo_zq(session, sym)
        except requests.RequestException as e:
            log.warning("Yahoo fetch failed for %s: %s", sym, e)
            got = None
        if got:
            got["contract_year"] = y
            got["contract_month"] = m
            out[sym] = got
        if m == 12:
            y, m = y + 1, 1
        else:
            m += 1
    return out


# ---------------------------------------------------------------------------
# FedWatch methodology (CME published day-count + bootstrap + convolution)
# ---------------------------------------------------------------------------
def month_day_counts(meeting: date) -> tuple[int, int, int]:
    """N pre-change days, M post-change days, D days in the month.

    CME counts the FOMC announcement day itself as pre-change (the new target
    is effective the following day).
    """
    d = calendar.monthrange(meeting.year, meeting.month)[1]
    n = meeting.day
    m = d - n
    return n, m, d


def incremental_steps(expected_25bp_moves: float) -> dict[int, float]:
    """Split E[steps] across the two adjacent integers (standard FedWatch)."""
    k = math.floor(expected_25bp_moves)
    frac = expected_25bp_moves - k
    if frac < 1e-15:
        return {int(k): 1.0}
    if (1 - frac) < 1e-15:
        return {int(k) + 1: 1.0}
    return {int(k): 1.0 - frac, int(k) + 1: frac}


def convolve(cum: dict[int, float], incr: dict[int, float]) -> dict[int, float]:
    out: dict[int, float] = defaultdict(float)
    for a, pa in cum.items():
        for b, pb in incr.items():
            out[a + b] += pa * pb
    return dict(out)


def range_label(low: float, high: float) -> str:
    return f"{low:.2f}-{high:.2f}"


def next_month(year: int, month: int) -> tuple[int, int]:
    return (year + 1, 1) if month == 12 else (year, month + 1)


def anchor_after(meet: date, next_meet: date | None, curve: dict[str, dict]) -> dict | None:
    """First no-meeting month after `meet` and before `next_meet`, if quoted.

    A month with no FOMC meeting prices a single flat rate, which is the
    cleanest observation of the post-meeting rate (CME's bootstrap anchor).
    Prefer this over inverting a meeting-month contract with only a few
    post-change days (M small), which is numerically unstable.
    """
    y, m = next_month(meet.year, meet.month)
    while True:
        if next_meet and (y, m) >= (next_meet.year, next_meet.month):
            return None
        if date(y, m, 1) > date(meet.year + 3, meet.month, 1):
            return None
        got = curve.get(zq_symbol(y, m))
        if got:
            return got
        y, m = next_month(y, m)


def parse_iso_date(x: Any) -> date | None:
    try:
        return date.fromisoformat(str(x)[:10])
    except (TypeError, ValueError):
        return None


def pull_past_meetings(client: Any, since: date) -> tuple[dict[date, str], str | None]:
    """Finalized/closed KXFEDDECISION events with meeting date >= since.

    Returns ({meeting_date: event_ticker}, error_or_None). Read-only; nothing
    from these events is logged as a Kalshi row.
    """
    out: dict[date, str] = {}
    err = None
    for status in ("closed", "settled"):
        try:
            for ev in iter_events(client, status=status, series_ticker=SERIES):
                md = meeting_date_from_event(ev)
                if md and md >= since:
                    out[md] = ev.get("event_ticker")
        except Exception as e:  # network / API: fall back to the calendar
            err = f"{type(e).__name__}"
            log.warning("past-meeting fetch (%s) failed: %s", status, err)
    return out, err


def carried_meetings(
    open_meetings: list[date],
    past: dict[date, str],
    effr_effective: date | None,
    today: date,
) -> tuple[list[date], dict[date, str]]:
    """Past meetings that must stay in the chain because EFFR hasn't absorbed them.

    Keep meeting M if M >= EFFR effective_date (and M is not already open and is
    before the first open meeting). Sources: Kalshi finalized/closed events
    (`past`) and KNOWN_MEETING_CALENDAR. Calendar dates in the future are ignored.
    """
    if effr_effective is None or not open_meetings:
        return [], {}
    first_open = min(open_meetings)
    cand: dict[date, str] = {}
    for d_ in KNOWN_MEETING_CALENDAR:
        md = parse_iso_date(d_)
        if md:
            cand[md] = "calendar"
    for md, ev in past.items():
        cand[md] = f"kalshi:{ev}"
    keep = {
        md: src for md, src in cand.items()
        if md >= effr_effective and md < first_open and md <= today and md not in open_meetings
    }
    return sorted(keep), keep


def contract_seed(
    dropped: date,
    next_meet: date | None,
    curve: dict[str, dict],
    s_start: float,
) -> tuple[float, str] | None:
    """Fallback seed: post-meeting rate implied by the dropped meeting's contracts.

    Same anchor logic as compute_fedwatch: prefer a quoted no-meeting-month
    contract after the meeting; else invert the meeting-month contract when
    enough post-change days remain; else use the month contract's average rate.
    """
    anchor = anchor_after(dropped, next_meet, curve)
    if anchor:
        got: tuple[float, str] | None = (anchor["implied_avg_rate"], anchor["symbol"])
    else:
        sym = zq_symbol(dropped.year, dropped.month)
        c = curve.get(sym)
        if not c:
            return None
        n, m_days, d = month_day_counts(dropped)
        a = c["implied_avg_rate"]
        got = ((d * a - n * s_start) / m_days, sym) if m_days >= 7 else (a, sym)
    # Sanity: a seed more than 1.00pp from the pre-decision EFFR is not credible.
    if abs(got[0] - s_start) > 1.0:
        return None
    return got


def compute_chain(
    open_meetings: list[date],
    carried: list[date],
    curve: dict[str, dict],
    effr: float,
    target_low: float,
    target_high: float,
) -> tuple[dict[date, dict], str, list[date]]:
    """Run compute_fedwatch with the carry-over rule. Returns (results, seed_method, chain)."""
    if not carried:
        chain = list(open_meetings)
        return compute_fedwatch(chain, curve, effr, target_low, target_high), "effr", chain
    chain = list(carried) + list(open_meetings)
    res = compute_fedwatch(chain, curve, effr, target_low, target_high)
    if all(res.get(c_, {}).get("ok") for c_ in carried):
        return res, "carried_meeting:" + "+".join(c_.isoformat() for c_ in carried), chain
    # Fallback: seed from the last dropped meeting's contract(s).
    seed = contract_seed(carried[-1], min(open_meetings), curve, effr)
    if seed is None:
        return {}, "unseeded", chain
    chain = list(open_meetings)
    res = compute_fedwatch(chain, curve, effr, target_low, target_high, seed=seed[0])
    return res, f"contract_seed:{seed[1]}", chain


def compute_fedwatch(
    meetings: list[date],
    curve: dict[str, dict],
    effr: float,
    target_low: float,
    target_high: float,
    seed: float | None = None,
) -> dict[date, dict]:
    """Bootstrap implied *per-meeting action* probabilities (FedWatch method).

    For a meeting month with average implied rate A = 100 - ZQ price:
        A = (N * S + M * E) / D
        x = (E - S) / 0.25
    S for the first meeting in the chain is the latest official EFFR (or `seed`,
    the fallback contract-implied post-rate of a dropped meeting); after that, S is the
    previous meeting's post-rate E (continuity). When a no-meeting month sits
    between two meetings, its implied rate is used as E (anchor). Otherwise E
    is inverted from the meeting-month contract, but only when M is large
    enough to be stable. Incremental 25bp splits are what Kalshi's
    cut/hold/hike contracts are about; cumulative target-range buckets are
    stored for reference but are not the Kalshi mapping.
    """
    width = target_high - target_low
    if abs(width - 0.25) > 1e-6:
        log.warning("target range width is %.3f, not 0.25; step grid may be off", width)

    results: dict[date, dict] = {}
    s = effr if seed is None else seed
    cum = {0: 1.0}

    for meet in meetings:
        sym = zq_symbol(meet.year, meet.month)
        c = curve.get(sym)
        n, m_days, d = month_day_counts(meet)
        rec: dict[str, Any] = {
            "meeting_date": meet.isoformat(),
            "zq_contract": sym,
            "n_pre": n,
            "m_post": m_days,
            "days_in_month": d,
            "s_pre": s,
            "ok": False,
            "missing_reason": None,
        }
        if not c:
            rec["missing_reason"] = f"no Yahoo quote for {sym}"
            results[meet] = rec
            continue
        a = c["implied_avg_rate"]
        rec.update({
            "zq_price": c["price"],
            "zq_implied_avg_rate": a,
            "zq_quote_ts_utc": c["quote_ts_utc"],
        })
        nxt = None
        idx = meetings.index(meet)
        if idx + 1 < len(meetings):
            nxt = meetings[idx + 1]
        anchor = anchor_after(meet, nxt, curve)
        e = None
        e_source = None
        inverted = None
        if anchor:
            e = anchor["implied_avg_rate"]
            e_source = f"anchor:{anchor['symbol']}"
        if m_days > 0:
            inverted = (d * a - n * s) / m_days
        # Prefer the no-meeting-month anchor. Invert only when there is no
        # anchor and enough post-change days for a stable E.
        min_m_for_inversion = 7
        if e is None:
            if inverted is None or m_days < min_m_for_inversion:
                rec["missing_reason"] = (
                    f"no no-meeting-month anchor after {meet.isoformat()} and "
                    f"M={m_days} post-change days is too small to invert {sym} stably"
                )
                rec["e_inverted"] = inverted
                results[meet] = rec
                continue
            e = inverted
            e_source = f"inverted:{sym}"
        elif inverted is not None:
            rec["e_inverted"] = inverted
            rec["e_anchor_vs_inverted_bp"] = (e - inverted) * 100
        x = (e - s) / 0.25
        rec.update({
            "e_post": e,
            "e_source": e_source,
            "expected_25bp_moves": x,
            "ok": True,
        })
        if abs(x) > 4:
            rec["warning"] = f"incremental expected moves x={x:.3f} is unusually large"
            rec["ok"] = False
            rec["missing_reason"] = rec["warning"]
            results[meet] = rec
            # Do not feed a blown-up E into later meetings.
            continue
        incr = incremental_steps(x)
        rec["incremental"] = {str(k): v for k, v in sorted(incr.items())}
        cum = convolve(cum, incr)
        cum = {k: v for k, v in cum.items() if v > 1e-15}
        total = sum(cum.values())
        if total > 0:
            cum = {k: v / total for k, v in cum.items()}
        rec["cum_steps"] = {str(k): v for k, v in sorted(cum.items())}
        buckets: dict[str, float] = {}
        for steps, p in cum.items():
            lo = target_low + steps * 0.25
            hi = target_high + steps * 0.25
            buckets[range_label(lo, hi)] = p
        rec["buckets"] = buckets
        # Kalshi KXFEDDECISION contracts are about the action *at this meeting*,
        # not the cumulative target vs today's target. Use the incremental split.
        mapped = {
            "Hold": incr.get(0, 0.0),
            "Cut 25bps": incr.get(-1, 0.0),
            "Cut >25bps": sum(p for s_, p in incr.items() if s_ <= -2),
            "Hike 25bps": incr.get(1, 0.0),
            "Hike >25bps": sum(p for s_, p in incr.items() if s_ >= 2),
        }
        rec["mapped"] = mapped
        results[meet] = rec
        s = e  # continuity: next meeting's pre-rate is this meeting's post-rate
    return results


def mapped_prob_for_outcome(fw: dict | None, outcome_info: dict) -> float | None:
    if not fw or not fw.get("ok"):
        return None
    mapped = fw.get("mapped") or {}
    name = outcome_info.get("outcome")
    if name in mapped:
        return float(mapped[name])
    return None


# ---------------------------------------------------------------------------
# Snapshot + append
# ---------------------------------------------------------------------------
def mid_price(bid: float | None, ask: float | None) -> float | None:
    if bid is None and ask is None:
        return None
    if bid is None:
        return ask
    if ask is None:
        return bid
    return (bid + ask) / 2.0


def pull_kalshi_markets(client: Any) -> list[dict]:
    events = list(
        iter_events(
            client,
            status="open",
            series_ticker=SERIES,
            with_nested_markets="true",
        )
    )
    rows: list[dict] = []
    for ev in events:
        markets = ev.get("markets") or []
        meet = meeting_date_from_event(ev)
        for m in markets:
            info = parse_outcome(m)
            bid = to_float(m.get("yes_bid_dollars") if m.get("yes_bid_dollars") is not None else m.get("yes_bid"))
            ask = to_float(m.get("yes_ask_dollars") if m.get("yes_ask_dollars") is not None else m.get("yes_ask"))
            last = to_float(m.get("last_price_dollars") if m.get("last_price_dollars") is not None else m.get("last_price"))
            # older payloads sometimes use integer cents for last/bid/ask
            if last is not None and last > 1.5:
                last = last / 100.0
            if bid is not None and bid > 1.5:
                bid = bid / 100.0
            if ask is not None and ask > 1.5:
                ask = ask / 100.0
            rows.append({
                "event_ticker": ev.get("event_ticker"),
                "event_title": ev.get("title"),
                "event_subtitle": ev.get("sub_title"),
                "meeting_date": meet.isoformat() if meet else None,
                "meeting_date_obj": meet,
                "mutually_exclusive": ev.get("mutually_exclusive"),
                "market_ticker": m.get("ticker"),
                "market_title": m.get("title"),
                "market_subtitle": m.get("yes_sub_title") or m.get("subtitle"),
                "custom_strike": json.dumps(m.get("custom_strike") or {}, sort_keys=True),
                **info,
                "kalshi_yes_bid": bid,
                "kalshi_yes_ask": ask,
                "kalshi_yes_last": last,
                "kalshi_yes_mid": mid_price(bid, ask),
                "kalshi_yes_bid_size": to_float(m.get("yes_bid_size_fp") or m.get("yes_bid_size")),
                "kalshi_yes_ask_size": to_float(m.get("yes_ask_size_fp") or m.get("yes_ask_size")),
                "kalshi_volume": to_float(m.get("volume_fp") or m.get("volume")),
                "kalshi_volume_24h": to_float(m.get("volume_24h_fp") or m.get("volume_24h")),
                "kalshi_open_interest": to_float(m.get("open_interest_fp") or m.get("open_interest")),
                "kalshi_status": m.get("status"),
                "kalshi_close_time": m.get("close_time"),
            })
    return rows


def append_frame(df: pd.DataFrame) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if CSV_PATH.exists():
        prev_cols = list(pd.read_csv(CSV_PATH, nrows=0).columns)
        if prev_cols == list(df.columns):
            df.to_csv(CSV_PATH, mode="a", header=False, index=False)
        else:  # schema changed: rewrite with union of columns, never misalign
            prev = pd.read_csv(CSV_PATH)
            pd.concat([prev, df], ignore_index=True)[list(dict.fromkeys(list(df.columns) + prev_cols))].to_csv(CSV_PATH, index=False)
    else:
        df.to_csv(CSV_PATH, index=False)
    if PARQUET_PATH.exists():
        prev = pd.read_parquet(PARQUET_PATH)
        out = pd.concat([prev, df], ignore_index=True)
    else:
        out = df
    out.to_parquet(PARQUET_PATH, index=False)


def summarize(df: pd.DataFrame, fw_status: dict, client_name: str, run_utc: datetime, run_et: datetime) -> dict:
    n_events = df["event_ticker"].nunique()
    n_markets = len(df)
    meetings = []
    for meet, g in df.groupby("meeting_date", sort=True):
        entry = {
            "meeting_date": meet,
            "event_ticker": g["event_ticker"].iloc[0],
            "zq_contract": g["zq_contract"].iloc[0],
            "zq_price": _json_num(g["zq_price"].iloc[0]),
            "fedwatch_ok": bool(g["fedwatch_missing"].eq(False).all()),
            "outcomes": [],
        }
        for _, r in g.sort_values("outcome_bps", key=lambda s: s.fillna(0)).iterrows():
            entry["outcomes"].append({
                "outcome": r["outcome"],
                "ticker": r["market_ticker"],
                "kalshi_bid": _json_num(r["kalshi_yes_bid"]),
                "kalshi_ask": _json_num(r["kalshi_yes_ask"]),
                "kalshi_last": _json_num(r["kalshi_yes_last"]),
                "kalshi_mid": _json_num(r["kalshi_yes_mid"]),
                "kalshi_volume": _json_num(r["kalshi_volume"]),
                "kalshi_oi": _json_num(r["kalshi_open_interest"]),
                "fedwatch_prob": _json_num(r["fedwatch_prob"]),
                "diff_mid": _json_num(r["diff_mid"]),
            })
        meetings.append(entry)
    return {
        "run_ts_utc": run_utc.isoformat(),
        "run_ts_et": run_et.isoformat(),
        "client": client_name,
        "n_events": int(n_events),
        "n_markets": int(n_markets),
        "fedwatch": fw_status,
        "meetings": meetings,
        "files": {
            "csv": str(CSV_PATH),
            "parquet": str(PARQUET_PATH),
        },
    }


def _json_num(x: Any):
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return None
    if isinstance(x, (int, float)):
        return round(float(x), 6)
    try:
        if pd.isna(x):
            return None
    except Exception:
        pass
    return x


def print_summary(summary: dict) -> None:
    fw = summary["fedwatch"]
    print(f"H18 Fed logger  {summary['run_ts_et']} ET / {summary['run_ts_utc']} UTC")
    print(f"Kalshi client: {summary['client']}")
    print(f"Open events: {summary['n_events']}   markets: {summary['n_markets']}")
    print(f"FedWatch status: {fw.get('status')}")
    print(f"  source: {fw.get('source')}")
    if fw.get("detail"):
        print(f"  detail: {fw['detail']}")
    if fw.get("effr") is not None:
        print(
            f"  EFFR {fw.get('effr')} (effective {fw.get('effr_effective_date')})  "
            f"target {fw.get('target_low')}-{fw.get('target_high')}"
        )
    print()
    for meet in summary["meetings"]:
        zq = f"{meet['zq_contract']} @ {meet['zq_price']}" if meet["zq_price"] is not None else "no ZQ"
        flag = "OK" if meet["fedwatch_ok"] else "FedWatch MISSING"
        print(f"=== {meet['meeting_date']}  {meet['event_ticker']}  {zq}  [{flag}]")
        print(
            f"{'outcome':<14} {'bid':>6} {'ask':>6} {'last':>6} {'mid':>6} "
            f"{'fw':>7} {'diff':>7}  ticker"
        )
        for o in meet["outcomes"]:
            def fmt(v, w, p=3):
                return f"{v:{w}.{p}f}" if v is not None else f"{'—':>{w}}"
            print(
                f"{o['outcome']:<14} {fmt(o['kalshi_bid'],6)} {fmt(o['kalshi_ask'],6)} "
                f"{fmt(o['kalshi_last'],6)} {fmt(o['kalshi_mid'],6)} "
                f"{fmt(o['fedwatch_prob'],7)} {fmt(o['diff_mid'],7)}  {o['ticker']}"
            )
        print()
    print(f"Appended to {summary['files']['csv']}")
    print(f"            {summary['files']['parquet']}")


def official_api_available(session: requests.Session) -> str:
    """Probe the official API only if a token is configured. Never print it."""
    import os

    token = os.environ.get("CME_FEDWATCH_TOKEN")
    if not token:
        return "not_configured"
    try:
        r = session.get(
            CME_OFFICIAL_FORECASTS,
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
        )
        if r.status_code == 200:
            return "ok"
        return f"http_{r.status_code}"
    except requests.RequestException as e:
        return f"error:{type(e).__name__}"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


CHAIN_LOG_COLUMNS = [
    "run_ts_et", "fedwatch_chain_seed", "fedwatch_chain_meetings",
    "carried_meetings", "carried_sources", "past_fetch_error",
    "effr", "effr_effective_date", "first_open_meeting", "first_open_s_pre",
]


def append_chain_log(row: dict) -> None:
    """Sidecar so fed_log.csv keeps its schema (old rows are never rewritten)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    new = not CHAIN_LOG_PATH.exists()
    with open(CHAIN_LOG_PATH, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CHAIN_LOG_COLUMNS)
        if new:
            w.writeheader()
        w.writerow({k: row.get(k) for k in CHAIN_LOG_COLUMNS})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--dry-run", action="store_true",
        help="fetch live data and run the full computation but append nothing to "
             "fed_log.csv/parquet, last_run.json or the chain sidecar; writes "
             "data/h18/dry_run/ files and prints counts only (no probabilities)",
    )
    args = ap.parse_args(argv)
    dry_run = bool(args.dry_run)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run_utc = datetime.now(tz=UTC)
    run_et = run_utc.astimezone(ET)

    client_name, client = make_kalshi_client()
    session = requests.Session()
    session.headers["User-Agent"] = YAHOO_UA

    kalshi_rows = pull_kalshi_markets(client)
    if not kalshi_rows:
        log.error("No open KXFEDDECISION markets returned")
        return 1

    meetings = sorted({r["meeting_date_obj"] for r in kalshi_rows if r["meeting_date_obj"]})

    fw_status: dict[str, Any] = {
        "status": "missing",
        "source": None,
        "detail": None,
        "effr": None,
        "effr_effective_date": None,
        "target_low": None,
        "target_high": None,
        "zq_quotes": 0,
        "official_api": official_api_available(session),
    }
    fw_by_meeting: dict[date, dict] = {}

    try:
        nyfed = fetch_nyfed_effr(session)
        fw_status.update({
            "effr": nyfed["effr"],
            "effr_effective_date": nyfed["effective_date"],
            "target_low": nyfed["target_low"],
            "target_high": nyfed["target_high"],
            "nyfed_source": nyfed["source"],
        })
    except Exception as e:
        nyfed = None
        fw_status["detail"] = f"NY Fed EFFR fetch failed: {type(e).__name__}: {e}"
        log.warning(fw_status["detail"])

    # Chain continuity: keep past meetings that EFFR does not yet reflect.
    carried: list[date] = []
    carried_src: dict[date, str] = {}
    past_err = None
    effr_eff = parse_iso_date(nyfed["effective_date"]) if nyfed else None
    if effr_eff is not None and meetings:
        past, past_err = pull_past_meetings(client, effr_eff)
        carried, carried_src = carried_meetings(meetings, past, effr_eff, run_et.date())
    chain_meetings = list(carried) + list(meetings)

    curve: dict[str, dict] = {}
    if chain_meetings:
        try:
            curve = fetch_zq_curve(session, chain_meetings[0], chain_meetings[-1])
            fw_status["zq_quotes"] = len(curve)
        except Exception as e:
            fw_status["detail"] = (
                (fw_status.get("detail") or "") + f" Yahoo ZQ curve failed: {type(e).__name__}: {e}"
            ).strip()
            log.warning(fw_status["detail"])

    seed_method = "effr"
    if nyfed and curve:
        fw_by_meeting, seed_method, chain_meetings = compute_chain(
            meetings,
            carried,
            curve,
            nyfed["effr"],
            nyfed["target_low"],
            nyfed["target_high"],
        )
        n_ok = sum(1 for v in fw_by_meeting.values() if v.get("ok"))
        if n_ok:
            quote_times = [c.get("quote_ts_utc") for c in curve.values() if c.get("quote_ts_utc")]
            as_of = max(quote_times).isoformat() if quote_times else None
            fw_status.update({
                "status": "derived_ok" if n_ok == len(chain_meetings) else "derived_partial",
                "source": (
                    "derived_from_zq_yahoo_and_nyfed_effr "
                    "(CME FedWatch methodology; NOT official FedWatch Tool/API)"
                ),
                "detail": (
                    "Official CME FedWatch API requires a paid OAuth token; "
                    "cmegroup.com is blocked for scraping from this host. "
                    f"Computed {n_ok}/{len(chain_meetings)} meetings from Yahoo ZQ.CBT "
                    "delayed quotes and NY Fed EFFR/target."
                ),
                "zq_as_of_utc": as_of,
                "meetings_computed": n_ok,
                "meetings_requested": len(chain_meetings),
                "chain_seed": seed_method,
            })
        else:
            fw_status.update({
                "status": "missing",
                "source": "placeholder",
                "detail": (
                    "ZQ quotes and EFFR were fetched but no meeting could be computed"
                    + ("; chain seed unavailable (carried meeting unusable and no contract seed)"
                       if seed_method == "unseeded" else "")
                    + "."
                ),
            })
    else:
        if not fw_status.get("detail"):
            fw_status["detail"] = (
                "FedWatch probabilities not available: need both NY Fed EFFR and the Yahoo ZQ curve."
            )
        fw_status["status"] = "missing"
        fw_status["source"] = "placeholder"

    # Assemble log rows
    out_rows: list[dict] = []
    for r in kalshi_rows:
        meet = r["meeting_date_obj"]
        fw = fw_by_meeting.get(meet) if meet else None
        fw_prob = mapped_prob_for_outcome(fw, r)
        missing = fw_prob is None
        reason = None
        if missing:
            if not meet:
                reason = "could not parse meeting date from event"
            elif not fw:
                reason = fw_status.get("detail") or "FedWatch not computed for this meeting"
            else:
                reason = fw.get("missing_reason") or "FedWatch probability not mapped"
        mid = r["kalshi_yes_mid"]
        last = r["kalshi_yes_last"]
        row = {
            "run_ts_utc": run_utc.isoformat(),
            "run_ts_et": run_et.isoformat(),
            "event_ticker": r["event_ticker"],
            "event_title": r["event_title"],
            "market_ticker": r["market_ticker"],
            "meeting_date": r["meeting_date"],
            "meeting_label": r["event_subtitle"],
            "outcome": r["outcome"],
            "outcome_label": f'{r["outcome"]} ({r["market_ticker"]})',
            "kalshi_market_title": r.get("market_title"),
            "fedwatch_outcome": r["outcome"],
            "outcome_side": r["outcome_side"],
            "outcome_bps": r["outcome_bps"],
            "custom_strike": r["custom_strike"],
            "kalshi_yes_bid": r["kalshi_yes_bid"],
            "kalshi_yes_ask": r["kalshi_yes_ask"],
            "kalshi_yes_last": r["kalshi_yes_last"],
            "kalshi_yes_mid": mid,
            "kalshi_yes_bid_size": r["kalshi_yes_bid_size"],
            "kalshi_yes_ask_size": r["kalshi_yes_ask_size"],
            "kalshi_volume": r["kalshi_volume"],
            "kalshi_volume_24h": r["kalshi_volume_24h"],
            "kalshi_open_interest": r["kalshi_open_interest"],
            "kalshi_status": r["kalshi_status"],
            "kalshi_close_time": r["kalshi_close_time"],
            "fedwatch_prob": fw_prob,
            "fedwatch_missing": missing,
            "fedwatch_missing_reason": reason if missing else None,
            "diff_mid": (None if missing or mid is None else mid - fw_prob),
            "diff_last": (None if missing or last is None else last - fw_prob),
            "fedwatch_source": ("derived_zq" if str(fw_status.get("status") or "").startswith("derived") else (fw_status.get("status") or "unavailable")),
            "fedwatch_source_detail": fw_status.get("source"),
            "fedwatch_status": fw_status.get("status"),
            "zq_contract": (fw or {}).get("zq_contract") or (zq_symbol(meet.year, meet.month) if meet else None),
            "zq_price": (fw or {}).get("zq_price"),
            "zq_implied_avg_rate": (fw or {}).get("zq_implied_avg_rate"),
            "zq_quote_ts_utc": (
                (fw or {}).get("zq_quote_ts_utc").isoformat()
                if (fw or {}).get("zq_quote_ts_utc") is not None
                else None
            ),
            "current_target_low": fw_status.get("target_low"),
            "current_target_high": fw_status.get("target_high"),
            "effr": fw_status.get("effr"),
            "effr_effective_date": fw_status.get("effr_effective_date"),
            "fedwatch_expected_25bp_moves": (fw or {}).get("expected_25bp_moves"),
            "fedwatch_s_pre": (fw or {}).get("s_pre"),
            "fedwatch_e_post": (fw or {}).get("e_post"),
            "fedwatch_e_source": (fw or {}).get("e_source"),
        }
        out_rows.append(row)

    df = pd.DataFrame(out_rows)
    first_open = min(meetings) if meetings else None
    first_open_s = (fw_by_meeting.get(first_open) or {}).get("s_pre") if first_open else None
    chain_info = {
        "run_ts_et": run_et.isoformat(),
        "fedwatch_chain_seed": seed_method,
        "fedwatch_chain_meetings": ";".join(m.isoformat() for m in chain_meetings),
        "carried_meetings": ";".join(m.isoformat() for m in carried),
        "carried_sources": ";".join(f"{m.isoformat()}={carried_src[m]}" for m in carried),
        "past_fetch_error": past_err,
        "effr": fw_status.get("effr"),
        "effr_effective_date": fw_status.get("effr_effective_date"),
        "first_open_meeting": first_open.isoformat() if first_open else None,
        "first_open_s_pre": first_open_s,
    }
    summary = summarize(df, fw_status, client_name, run_utc, run_et)
    summary["chain"] = chain_info
    if dry_run:
        DRY_RUN_DIR.mkdir(parents=True, exist_ok=True)
        stamp = run_et.strftime("%Y%m%dT%H%M%S")
        out_csv = DRY_RUN_DIR / f"dry_rows_{stamp}.csv"
        out_json = DRY_RUN_DIR / f"dry_summary_{stamp}.json"
        df.to_csv(out_csv, index=False)
        out_json.write_text(json.dumps(summary, indent=2, default=str) + "\n")
        print(f"H18 DRY RUN {run_et.isoformat()} (nothing appended to fed_log.csv/parquet/last_run.json/sidecar)")
        print(f"events={int(df['event_ticker'].nunique())} markets={len(df)} "
              f"open_meetings={len(meetings)} carried_meetings={len(carried)} "
              f"chain_meetings={len(chain_meetings)} fedwatch_status={fw_status.get('status')}")
        print(f"seed_method={seed_method} first_open_meeting={chain_info['first_open_meeting']} "
              f"first_open_s_pre={first_open_s} effr={chain_info['effr']} "
              f"effr_effective_date={chain_info['effr_effective_date']}")
        print(f"carried={chain_info['carried_sources'] or 'none'} past_fetch_error={past_err}")
        print(f"output {out_csv} sha256={sha256_file(out_csv)}")
        print(f"output {out_json} sha256={sha256_file(out_json)}")
        return 0
    append_frame(df)
    append_chain_log(chain_info)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SUMMARY_PATH.write_text(json.dumps(summary, indent=2, default=str) + "\n")
    print_summary(summary)
    print(f"Chain: seed={seed_method} meetings={chain_info['fedwatch_chain_meetings']}")
    print(f"Summary JSON: {SUMMARY_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
