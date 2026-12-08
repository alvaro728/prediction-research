"""Universe builder: metadata only (pre-registration section 2).

Reads series, event and market METADATA from Kalshi's public API. The market object the API returns for a settled
market contains its result, settlement value and final prices. `sanitize_market` keeps an allow-list of fields
and drops everything else the moment a payload is parsed, so no outcome and no price ever reaches memory
beyond that function, a file or a log. `settlement_ts` is dropped too: it is not needed before the join and its
timing relative to close_time could hint at the outcome.

One deliberate exception stays in: `close_time`. At PR #4 head eef3931 the entry and the fill cutoff are
event-level: latest settled close minus 25 hours, earliest settled close minus 2 hours. A market that is not
finalized or settled does not move those anchors. The within-event spread is still stored as a diagnostic.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timezone

import pandas as pd

from .config import HOLDOUT_START
from .simulate import event_anchors, parse_ts_us

MONTHS = {m: i for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
DATE_CODE = re.compile(r"(\d{2})(" + "|".join(MONTHS) + r")(\d{2})")
COUNT_RULES = re.compile(r"how (long|many|often)|number of times|duration|total count", re.I)
FINAL_STATUSES = ("finalized", "settled")

# Allow-list. Anything not named here is dropped: results, settlement values, prices, bids, asks, previous_*,
# last_*, expiration_value, settlement_ts, occurrence_datetime (unreliable per Alvaro, not used).
MARKET_FIELDS = ("ticker", "event_ticker", "status", "market_type", "strike_type", "custom_strike", "yes_sub_title",
                 "open_time", "close_time", "created_time", "expected_expiration_time", "latest_expiration_time",
                 "can_close_early", "early_close_condition", "price_level_structure", "volume_fp", "rules_primary")
EVENT_FIELDS = ("event_ticker", "series_ticker", "title", "sub_title", "strike_period", "mutually_exclusive")


def _suffix(event_ticker: str) -> str:
    return event_ticker.split("-", 1)[1] if "-" in event_ticker else ""


def _valid_date_matches(suffix: str) -> list[tuple[int, int, date, str]]:
    """Non-overlapping valid YYMONDD codes, including two codes jammed together (`26OCT1526NOV01`)."""
    found = []
    i = 0
    while i <= len(suffix) - 7:
        m = DATE_CODE.match(suffix, i)
        if m:
            try:
                d = date(2000 + int(m.group(1)), MONTHS[m.group(2)], int(m.group(3)))
            except ValueError:
                i += 1
                continue
            found.append((i, m.end(), d, m.group(0)))
            i = m.end()
            continue
        i += 1
    return found


def parse_event_date(event_ticker: str) -> date | None:
    """The embedded YYMONDD in the event ticker. Exactly one valid match is kept; any other count is excluded.

    A prefix or suffix around the code is allowed (`DJT26MAR17`, `26OCT15B`). Two valid codes, or none, return None.
    """
    matches = _valid_date_matches(_suffix(event_ticker))
    if len(matches) != 1:
        return None
    return matches[0][2]


def describe_date_code(event_ticker: str) -> dict | None:
    """How an embedded date code was handled. A bare YYMONDD that is the whole suffix is not listed."""
    suffix = _suffix(event_ticker)
    matches = _valid_date_matches(suffix)
    if len(matches) == 1:
        start, end, d, span = matches[0]
        if start == 0 and end == len(suffix):
            return None
        return {"ticker": event_ticker, "handled": "parsed", "event_date": d.isoformat(), "span": span, "suffix": suffix}
    if len(matches) > 1:
        return {"ticker": event_ticker, "handled": "excluded", "reason": "multiple_valid_YYMONDD",
                "event_date": None, "suffix": suffix}
    return None


def date_code_rows(event_tickers) -> list[dict]:
    rows = [describe_date_code(t) for t in event_tickers]
    return sorted((r for r in rows if r), key=lambda r: r["ticker"])


def record_historical_cutoff(observed) -> dict:
    """The dev/holdout split stays 7 October 2026. The API value is recorded and does not move it."""
    return {"fixed_holdout_start": HOLDOUT_START.isoformat(), "observed_historical_cutoff": observed, "split_changed": False}


def window_of(event_date: date | None, window_end: date) -> str:
    if event_date is None:
        return "undated"
    if event_date < HOLDOUT_START:
        return "dev"
    return "holdout_R" if event_date <= window_end else "future"


def sanitize_market(raw: dict) -> dict:
    return {k: raw.get(k) for k in MARKET_FIELDS}


def sanitize_event(raw: dict) -> dict:
    return {k: raw.get(k) for k in EVENT_FIELDS}


def series_fee_screen(series: list[dict], series_changes: list[dict], event_changes: list[dict]) -> tuple[dict, dict]:
    """Keep series that are `quadratic` with multiplier 1 now and in every recorded change; drop duration series.

    Returns (kept: ticker -> series row, excluded: ticker -> reason) and event overrides (event -> change rows).
    """
    ok_fee = lambda t, m: t == "quadratic" and float(m or 0) == 1.0  # noqa: E731
    bad_hist = {c["series_ticker"] for c in series_changes if not ok_fee(c.get("fee_type"), c.get("fee_multiplier"))}
    kept, excluded = {}, {}
    for s in series:
        t = s["ticker"]
        if "DURATION" in t:
            excluded[t] = "duration_ticker"
        elif not ok_fee(s.get("fee_type"), s.get("fee_multiplier")):
            excluded[t] = f"fee_type={s.get('fee_type')} multiplier={s.get('fee_multiplier')}"
        elif t in bad_hist:
            excluded[t] = "series_fee_change_to_non_quadratic"
        else:
            kept[t] = s
    overrides: dict[str, list] = {}
    for c in event_changes:
        if c.get("fee_type_override") is not None or c.get("fee_multiplier_override") is not None:
            overrides.setdefault(c["event_ticker"], []).append(c)
    return kept, excluded, overrides


def build_rows(series_row: dict, events: list[dict], window_end: date) -> tuple[list[dict], list[dict]]:
    """Event and market metadata rows for one series. `events` carry nested `markets` (raw, sanitized here)."""
    ev_rows, mk_rows = [], []
    for e in events:
        ev = sanitize_event(e)
        d = parse_event_date(ev["event_ticker"])
        w = window_of(d, window_end)
        markets = [sanitize_market(m) for m in e.get("markets") or []]
        closes = [pd.Timestamp(m["close_time"]).tz_convert("UTC") for m in markets if m.get("close_time")]
        cmax = max(closes) if closes else None
        anchors = anchors_for_markets(markets)
        ev_rows.append({**ev, "series_ticker": series_row["ticker"], "event_date": d, "window": w, "n_markets": len(markets)})
        for m in markets:
            lag = (cmax - pd.Timestamp(m["close_time"]).tz_convert("UTC")).total_seconds() if cmax is not None and m.get("close_time") else None
            mk_rows.append({**m, "series_ticker": series_row["ticker"], "event_date": d, "window": w,
                            "fee_type": series_row.get("fee_type"), "fee_multiplier": series_row.get("fee_multiplier"),
                            "close_lag_vs_event_max_s": lag, **anchors})
    return ev_rows, mk_rows


def flag_markets(mk: pd.DataFrame, event_overrides: dict) -> pd.DataFrame:
    """Add `exclusion` (empty if in the universe). Result-based exclusions (void, scalar) cannot be applied
    blind; they are applied after the guarded settlement join and counted in the data-quality table."""
    if mk.empty:
        return mk.assign(exclusion=pd.Series(dtype=str), in_universe=pd.Series(dtype=bool),
                         rules_count_flag=pd.Series(dtype=bool))
    ex = pd.Series("", index=mk.index)
    ex = ex.mask(mk["window"] != "holdout_R", "window_" + mk["window"].astype(str))
    ex = ex.mask((ex == "") & ~mk["status"].isin(FINAL_STATUSES), "status_" + mk["status"].astype(str))
    ex = ex.mask((ex == "") & mk["event_ticker"].isin(list(event_overrides)), "event_fee_override")
    ex = ex.mask((ex == "") & (mk["market_type"] != "binary"), "not_binary")
    mk = mk.assign(exclusion=ex, in_universe=ex == "")
    mk["rules_count_flag"] = mk["rules_primary"].fillna("").map(lambda s: bool(COUNT_RULES.search(s)))
    return mk


def universe_hash(mk: pd.DataFrame) -> str:
    """Stable hash of the frozen universe: sorted market tickers with close_time."""
    u = mk[mk["in_universe"]].sort_values("ticker")
    blob = "\n".join(f"{t},{c}" for t, c in zip(u["ticker"], u["close_time"]))
    return hashlib.sha256(blob.encode()).hexdigest()


def fetch_universe(client, window_end: date, log=print, series_filter=None) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Walk Mentions series -> settled events (nested markets) with the public API. Metadata only."""
    t0 = datetime.now(timezone.utc)
    series = client.get("/series", category="Mentions").get("series") or []
    sc = client.get("/series/fee_changes", show_historical="true").get("series_fee_change_arr") or []
    ec = list(client.paginate("/events/fee_changes", "event_fee_changes", limit=1000))
    kept, excluded, overrides = series_fee_screen(series, sc, ec)
    if series_filter:
        kept = {k: v for k, v in kept.items() if k in series_filter}
    ev_rows, mk_rows = [], []
    for i, (t, s) in enumerate(sorted(kept.items()), 1):
        events = list(client.paginate("/events", "events", series_ticker=t, status="settled", with_nested_markets="true", limit=200))
        e, m = build_rows(s, events, window_end)
        ev_rows += e
        mk_rows += m
        if i % 50 == 0:
            log(f"  series {i}/{len(kept)}: {len(ev_rows)} events, {len(mk_rows)} markets so far")
    events_df, mk = pd.DataFrame(ev_rows), flag_markets(pd.DataFrame(mk_rows), overrides)
    cutoff = client.get("/historical/cutoff")
    manifest = {"fetched_at_utc": t0.isoformat(), "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                "window_end": window_end.isoformat(), "holdout_start": HOLDOUT_START.isoformat(),
                "series_listed": len(series), "series_kept": len(kept), "series_excluded": excluded,
                "event_fee_overrides": overrides, "series_fee_changes_seen": len(sc),
                "historical_cutoff": cutoff, "holdout_split": record_historical_cutoff(cutoff),
                "date_code_handling": date_code_rows(events_df["event_ticker"].unique() if len(events_df) else []),
                "universe_hash": universe_hash(mk) if len(mk) else None}
    return events_df, mk, manifest


def summarize(events: pd.DataFrame, mk: pd.DataFrame) -> dict:
    """Counts only. No price, no result."""
    u = mk[mk["in_universe"]]
    ev = events.groupby("window").size().to_dict() if len(events) else {}
    und = mk[mk["window"] == "undated"]
    lag = u["close_lag_vs_event_max_s"].dropna()
    return {
        "events_by_window": ev,
        "universe_events": int(u["event_ticker"].nunique()), "universe_markets": int(len(u)),
        "universe_series": int(u["series_ticker"].nunique()),
        "markets_by_exclusion": mk[mk["exclusion"] != ""]["exclusion"].value_counts().to_dict(),
        "events_by_family": u.drop_duplicates("event_ticker")["series_ticker"].map(family).value_counts().to_dict(),
        "undated_markets_listed": int(len(und)),
        "undated_markets_closing_in_holdout_range": int((pd.to_datetime(und["close_time"], utc=True, errors="coerce", format="ISO8601")
                                                          >= pd.Timestamp(HOLDOUT_START, tz="UTC")).sum()),
        "rules_count_flag_markets": int(u["rules_count_flag"].sum()),
        "rules_count_flag_series": sorted(u[u["rules_count_flag"]]["series_ticker"].unique().tolist()),
        "close_lag_vs_event_max": {"markets": int(len(lag)), "share_over_60s": float((lag > 60).mean()) if len(lag) else None,
                                   "share_over_600s": float((lag > 600).mean()) if len(lag) else None,
                                   "max_s": float(lag.max()) if len(lag) else None},
    }


def family(series_ticker: str) -> str:
    """A8 default at eef3931. A series ticker containing EARNINGS is an earnings call. Everything else is other.

    Political speech is not assigned. This is a heuristic, labelled as one, and it is not fit from P&L.
    """
    return "earnings_call" if "EARNINGS" in series_ticker else "other_mentions"


ANCHOR_FIELDS = ("entry_us", "cutoff_us", "sensitivity_cutoff_us", "latest_close_us", "earliest_close_us")


def anchors_for_markets(markets: list[dict]) -> dict:
    """Latest and earliest close over every settled market in the event.

    Status `finalized` or `settled` is enough. The result is not a filter: void and scalar markets stay in
    the anchor. An open market's placeholder close_time does not. P&L later keeps only yes/no results.
    """
    closes = [parse_ts_us(m["close_time"]) for m in markets
              if m.get("status") in FINAL_STATUSES and m.get("close_time")]
    if not closes:
        return {k: None for k in ANCHOR_FIELDS}
    return event_anchors(closes)
