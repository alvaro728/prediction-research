#!/usr/bin/env python3
"""Re-run H2 on real bid/ask quotes, with event-clustered intervals.

The workbench result (about +0.9c net) priced the longshot gap off hourly
candle VWAP and subtracted half the hourly bar's closing bid-ask. This script
uses the YES bid and ask on each candlestick (the open and the close of the
bar), on 1-minute bars for the markets that clear the hourly screen, and
clusters bootstrap draws by event.

Read-only. Public market data only. No orders, no keys.

  python3 research/h2_rerun.py --out research/h2_spread_results.json

Prices in the JSON are dollars per contract (0.01 = 1 cent). The decision
window is 24 to 72 hours before close, the same window as the workbench run.
"""
from __future__ import annotations

import argparse
import heapq
import json
import logging
import math
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from prlib.fees import CENT, series_multipliers  # noqa: E402
from prlib.h2spread import (  # noqa: E402
    LONGSHOT,
    as_float,
    concentration,
    no_side_taker_fee,
    pack_candle_batches,
    parse_candle,
    summarize_rows,
)
from prlib.kalshi import Kalshi, KalshiError  # noqa: E402
from prlib.pull import series_of  # noqa: E402

LOG = logging.getLogger("h2_rerun")
SINCE = int(datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp())


def parse_ts(value) -> int | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def iso(ts: int | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def volume_of(market: dict) -> float:
    return as_float(market.get("volume_fp")) or as_float(market.get("volume")) or 0.0


def enrich(row: dict, market: dict) -> dict:
    mult = market["fee_multiplier"]
    out = {
        **row,
        "ticker": market["ticker"],
        "event": market["event"],
        "series": market["series"],
        "category": market["category"],
        "tier": market["tier"],
        "fee_type": market["fee_type"],
        "y": 1.0 if market["result"] == "yes" else 0.0,
    }
    mean = row.get("mean")
    if mean is not None and 0 < mean < 1:
        out["fee_mean"] = no_side_taker_fee(mean, mult)
        out["fee_mean_cent"] = no_side_taker_fee(mean, mult, precision=CENT)
    else:
        out["fee_mean"] = out["fee_mean_cent"] = None
    for src, dest in (("bid_avg", "fee_bid"), ("bid_min", "fee_bid_min")):
        bid = row.get(src)
        out[dest] = no_side_taker_fee(bid, mult) if bid is not None and 0 < bid < 1 else None
    out["half_close"] = None if row.get("spread_close") is None else row["spread_close"] / 2
    out["half_avg"] = None if row.get("spread_avg") is None else row["spread_avg"] / 2
    out["half_wider"] = None if row.get("spread_wider") is None else row["spread_wider"] / 2
    return out


def longshot_means(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("mean") is not None and 0 < r["mean"] < LONGSHOT]


def sellable(rows: list[dict], bid_key: str) -> list[dict]:
    """Bars whose trade mean and observed bid are both under 10c."""
    kept = []
    for r in longshot_means(rows):
        bid = r.get(bid_key)
        if bid is not None and 0 < bid < LONGSHOT:
            kept.append(r)
    return kept


def one_sided_share(rows: list[dict]) -> dict:
    sub = longshot_means(rows)
    total = sum(r["vol"] for r in sub)
    missing = sum(r["vol"] for r in sub if not r.get("two_sided"))
    return {
        "sub10_contracts": total,
        "one_sided_contracts": missing,
        "one_sided_share": (missing / total) if total else None,
    }


def flat_share(rows: list[dict]) -> float | None:
    sub = longshot_means(rows)
    total = sum(r["vol"] for r in sub)
    if not total:
        return None
    flat = sum(r["vol"] for r in sub if r.get("fee_type") == "flat")
    return flat / total


def block_ticker(block: dict) -> str | None:
    return block.get("market_ticker") or block.get("ticker")


def fetch_batch(k: Kalshi, tickers: list[str], start: int, end: int, period: int) -> list[dict]:
    try:
        return k.batch_candlesticks(tickers, start, end, period)
    except KalshiError as exc:
        if exc.reason == "http_400" and len(tickers) > 1:
            mid = len(tickers) // 2
            LOG.info("splitting a %s-ticker batch after HTTP 400", len(tickers))
            return fetch_batch(k, tickers[:mid], start, end, period) + fetch_batch(
                k, tickers[mid:], start, end, period
            )
        raise


def pull_live_batch(k: Kalshi, markets: list[dict], period: int, lookback: int, min_hours: int) -> tuple[list[dict], int]:
    by_ticker = {m["ticker"]: m for m in markets}
    ordered = sorted(markets, key=lambda m: m["close_ts"])

    def start_of(m):
        return m["close_ts"] - lookback * 3600

    def end_of(m):
        return m["close_ts"] - min_hours * 3600

    batches = pack_candle_batches(
        ordered, start_of, end_of, period_minutes=period, max_periods=9000, max_tickers=100
    )
    rows: list[dict] = []
    errors = 0
    LOG.info("live period=%sm batches=%s markets=%s", period, len(batches), len(markets))
    for i, (start, end, group) in enumerate(batches, 1):
        if i == 1 or i % 25 == 0 or i == len(batches):
            LOG.info("live batch %s/%s tickers=%s", i, len(batches), len(group))
        try:
            blocks = fetch_batch(k, [m["ticker"] for m in group], start, end, period)
        except KalshiError as exc:
            errors += 1
            LOG.warning("batch failed (%s): %s", exc.reason, exc)
            continue
        got = {block_ticker(b): b for b in blocks}
        for market in group:
            for candle in (got.get(market["ticker"]) or {}).get("candlesticks") or []:
                parsed = parse_candle(candle, market["close_ts"], min_hours, lookback)
                if parsed:
                    rows.append(enrich(parsed, by_ticker[market["ticker"]]))
    LOG.info("live period=%sm rows=%s errors=%s", period, len(rows), errors)
    return rows, errors


def pull_historical_bars(k: Kalshi, markets: list[dict], period: int, lookback: int, min_hours: int) -> tuple[list[dict], int]:
    rows: list[dict] = []
    errors = 0
    LOG.info("historical period=%sm markets=%s", period, len(markets))
    for i, market in enumerate(markets, 1):
        if i == 1 or i % 25 == 0 or i == len(markets):
            LOG.info("historical %s/%s %s", i, len(markets), market["ticker"])
        start = market["close_ts"] - lookback * 3600
        end = market["close_ts"] - min_hours * 3600
        try:
            candles = k.historical_candlesticks(market["ticker"], start, end, period)
        except KalshiError as exc:
            errors += 1
            LOG.warning("historical %s failed (%s)", market["ticker"], exc.reason)
            continue
        for candle in candles:
            parsed = parse_candle(candle, market["close_ts"], min_hours, lookback)
            if parsed:
                rows.append(enrich(parsed, market))
    LOG.info("historical period=%sm rows=%s errors=%s", period, len(rows), errors)
    return rows, errors


def slim_market(raw: dict, meta: dict, tier: str) -> dict | None:
    if raw.get("result") not in ("yes", "no"):
        return None
    event = raw.get("event_ticker") or ""
    series = series_of(event) if event else ""
    if not series or series == "KXMVE":
        return None
    close_ts = parse_ts(raw.get("close_time"))
    open_ts = parse_ts(raw.get("open_time"))
    if close_ts is None:
        return None
    info = meta.get(series) or {}
    taker_m, _maker_m = series_multipliers(info)
    return {
        "ticker": raw["ticker"],
        "event": event,
        "series": series,
        "category": info.get("category") or "Unknown",
        "fee_multiplier": taker_m,
        "fee_type": info.get("fee_type") or "quadratic",
        "result": raw["result"],
        "close_ts": close_ts,
        "open_ts": open_ts,
        "volume": volume_of(raw),
        "tier": tier,
    }


def lifetime_ok(market: dict, min_life_hours: float) -> bool:
    if market["open_ts"] is None:
        return False
    return (market["close_ts"] - market["open_ts"]) >= min_life_hours * 3600


SCAN_STATE = Path("/tmp/h2_scan_state.json")


def _restore_heaps(saved: dict) -> tuple[dict, int]:
    heaps: dict[str, list] = {}
    seq = int(saved.get("seq") or 0)
    for cat, markets in (saved.get("heaps") or {}).items():
        heap: list = []
        for market in markets:
            seq += 1
            heapq.heappush(heap, (market["volume"], seq, market))
        heaps[cat] = heap
    return heaps, seq


def _dump_scan(cursor, pages, scanned, first_close, last_close, series_volume, heaps, seq) -> None:
    payload = {
        "cursor": cursor,
        "pages": pages,
        "scanned": scanned,
        "first_close": first_close,
        "last_close": last_close,
        "seq": seq,
        "series_volume": series_volume,
        "heaps": {cat: [item[2] for item in heap] for cat, heap in heaps.items()},
    }
    tmp = SCAN_STATE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload))
    tmp.replace(SCAN_STATE)


def scan_live(k: Kalshi, meta: dict, per_category: int, min_volume: float, min_life: float,
              max_pages: int, resume: bool) -> tuple[list[dict], dict]:
    cutoff = k.historical_cutoff()
    min_ts = parse_ts(cutoff["market_settled_ts"])
    heaps: dict[str, list] = {}
    series_volume: dict[str, float] = defaultdict(float)
    seq = 0
    pages = 0
    scanned = 0
    cursor = None
    first_close = last_close = None
    if resume and SCAN_STATE.exists():
        saved = json.loads(SCAN_STATE.read_text())
        heaps, seq = _restore_heaps(saved)
        series_volume = defaultdict(float, saved.get("series_volume") or {})
        cursor = saved.get("cursor")
        pages = int(saved.get("pages") or 0)
        scanned = int(saved.get("scanned") or 0)
        first_close = saved.get("first_close")
        last_close = saved.get("last_close")
        LOG.info("resuming live scan at page %s, last close %s", pages, last_close)
    exhausted = False
    while True:
        data = k.get(
            "/markets",
            limit=1000,
            status="settled",
            min_settled_ts=min_ts,
            mve_filter="exclude",
            cursor=cursor,
        )
        markets = data.get("markets") or []
        pages += 1
        for raw in markets:
            scanned += 1
            close_s = raw.get("close_time")
            if close_s:
                first_close = first_close or close_s
                last_close = close_s
            # Most settled rows are short-lived contracts. Skip them before the series lookup.
            if volume_of(raw) < min_volume:
                continue
            open_ts = parse_ts(raw.get("open_time"))
            close_ts = parse_ts(raw.get("close_time"))
            if open_ts is None or close_ts is None or (close_ts - open_ts) < min_life * 3600:
                continue
            slim = slim_market(raw, meta, "live")
            if slim is None:
                continue
            series_volume[slim["series"]] += slim["volume"]
            heap = heaps.setdefault(slim["category"], [])
            seq += 1
            item = (slim["volume"], seq, slim)
            if len(heap) < per_category:
                heapq.heappush(heap, item)
            elif slim["volume"] > heap[0][0]:
                heapq.heapreplace(heap, item)
        cursor = data.get("cursor")
        if pages % 100 == 0:
            LOG.info("scanned %s pages, %s markets, last close %s", pages, scanned, last_close)
            _dump_scan(cursor, pages, scanned, first_close, last_close, series_volume, heaps, seq)
        if not cursor or not markets or (max_pages and pages >= max_pages):
            exhausted = not cursor or not markets
            break
    _dump_scan(cursor, pages, scanned, first_close, last_close, series_volume, heaps, seq)
    kept = [item[2] for heap in heaps.values() for item in heap]
    info = {
        "cutoff": cutoff.get("market_settled_ts"),
        "scanned_markets": scanned,
        "scanned_pages": pages,
        "scan_exhausted": exhausted,
        "first_close_seen": first_close,
        "last_close_seen": last_close,
        "live_markets_kept": len(kept),
        "categories_kept": {cat: len(heap) for cat, heap in sorted(heaps.items())},
    }
    LOG.info("live scan kept %s markets across %s categories (exhausted=%s)", len(kept), len(heaps), exhausted)
    return kept, {"scan": info, "series_volume": dict(series_volume), "meta": meta}


def historical_markets(k: Kalshi, meta: dict, series_volume: dict, per_category: int, cap: int,
                       min_volume: float, min_life: float, max_pages: int, cutoff_ts: int) -> list[dict]:
    by_cat: dict[str, list] = defaultdict(list)
    for series, vol in series_volume.items():
        cat = (meta.get(series) or {}).get("category") or "Unknown"
        by_cat[cat].append((vol, series))
    picked: list[dict] = []
    seen = set()
    for cat in sorted(by_cat):
        if len(picked) >= cap:
            break
        ranked = sorted(by_cat[cat], reverse=True)
        if not ranked:
            continue
        series = ranked[0][1]
        got: list[dict] = []
        pages = 0
        cursor = None
        while len(got) < per_category and pages < max_pages:
            data = k.get("/historical/markets", limit=1000, series_ticker=series, cursor=cursor)
            pages += 1
            for raw in data.get("markets") or []:
                slim = slim_market(raw, meta, "hist")
                if slim is None or slim["ticker"] in seen:
                    continue
                if slim["close_ts"] < SINCE or slim["close_ts"] >= cutoff_ts:
                    continue
                if slim["volume"] < min_volume or not lifetime_ok(slim, min_life):
                    continue
                got.append(slim)
                seen.add(slim["ticker"])
                if len(got) >= per_category:
                    break
            cursor = data.get("cursor")
            if not cursor or not data.get("markets"):
                break
        room = cap - len(picked)
        picked.extend(got[:room])
        LOG.info("historical %s %s: kept %s (pages %s)", cat, series, len(got[:room]), pages)
    return picked


def verify_hour_against_minute(hourly_rows: list[dict], minute_rows: list[dict], limit: int = 300) -> dict:
    """The hourly close quote should equal the 1-minute bar that ends at the same timestamp."""
    minutes = {(r["ticker"], r["end_ts"]): r for r in minute_rows}
    checked = matched = 0
    worst = 0.0
    for row in hourly_rows:
        other = minutes.get((row["ticker"], row["end_ts"]))
        if other is None or row.get("bid_close") is None or other.get("bid_close") is None:
            continue
        checked += 1
        diff = max(abs(row["bid_close"] - other["bid_close"]), abs((row.get("ask_close") or 0) - (other.get("ask_close") or 0)))
        worst = max(worst, diff)
        if diff < 1e-9:
            matched += 1
        if checked >= limit:
            break
    return {"checked": checked, "exact_matches": matched, "worst_abs_diff": worst}


def methods(rows: list[dict], n_boot: int, seed: int) -> dict:
    means = longshot_means(rows)
    both = [r for r in means if r.get("half_close") is not None and r.get("half_avg") is not None]
    out = {
        "hourly_or_bar_close": summarize_rows(means, "mean", "fee_mean", "half_close", n_boot=n_boot, seed=seed),
        "open_and_close_quotes": summarize_rows(means, "mean", "fee_mean", "half_avg", n_boot=n_boot, seed=seed),
        "wider_of_open_and_close": summarize_rows(means, "mean", "fee_mean", "half_wider", n_boot=n_boot, seed=seed),
        "same_bars_close_vs_both_quotes": {
            "close_only": summarize_rows(both, "mean", "fee_mean", "half_close", n_boot=n_boot, seed=seed),
            "open_and_close": summarize_rows(both, "mean", "fee_mean", "half_avg", n_boot=n_boot, seed=seed),
        },
        "sell_at_observed_bid": summarize_rows(sellable(rows, "bid_avg"), "bid_avg", "fee_bid", None, n_boot=n_boot, seed=seed),
        "sell_at_worse_bid": summarize_rows(sellable(rows, "bid_min"), "bid_min", "fee_bid_min", None, n_boot=n_boot, seed=seed),
        "one_sided_books": one_sided_share(rows),
        "flat_fee_volume_share": flat_share(rows),
    }
    # Whole-cent fee on the same open-and-close rows, the conservative rounding.
    cent_rows = []
    for r in means:
        if r.get("half_avg") is None or r.get("fee_mean_cent") is None:
            continue
        cent_rows.append({**r, "fee_mean": r["fee_mean_cent"]})
    out["open_and_close_cent_rounding"] = summarize_rows(cent_rows, "mean", "fee_mean", "half_avg", n_boot=n_boot, seed=seed)
    return out


def category_table(rows: list[dict], n_boot: int, seed: int) -> list[dict]:
    """Headline by category: sell the longshot at the observed bid. Not a search for a winner."""
    grouped: dict[str, list] = defaultdict(list)
    for row in sellable(rows, "bid_avg"):
        grouped[row["category"]].append(row)
    table = []
    for cat, group in sorted(grouped.items(), key=lambda kv: -sum(r["vol"] for r in kv[1])):
        summary = summarize_rows(group, "bid_avg", "fee_bid", None, n_boot=min(n_boot, 1000), seed=seed)
        summary["category"] = cat
        table.append(summary)
    return table


def event_concentration(rows: list[dict]) -> dict:
    kept = sellable(rows, "bid_avg")
    return {
        "event": concentration([r["vol"] for r in kept], [r["event"] for r in kept]),
        "category": concentration([r["vol"] for r in kept], [r["category"] for r in kept]),
        "series": concentration([r["vol"] for r in kept], [r["series"] for r in kept]),
    }


def select_minute_markets(hourly_rows: list[dict], markets: list[dict], per_category: int, cap: int) -> list[dict]:
    volume: dict[str, float] = defaultdict(float)
    for row in longshot_means(hourly_rows):
        volume[row["ticker"]] += row["vol"]
    by_ticker = {m["ticker"]: m for m in markets}
    by_cat: dict[str, list] = defaultdict(list)
    for ticker, vol in volume.items():
        market = by_ticker.get(ticker)
        if market is None:
            continue
        by_cat[market["category"]].append((vol, ticker))
    picked = []
    for cat in sorted(by_cat):
        ranked = sorted(by_cat[cat], reverse=True)
        for _vol, ticker in ranked[:per_category]:
            picked.append(by_ticker[ticker])
    if len(picked) > cap:
        picked.sort(key=lambda m: -volume[m["ticker"]])
        picked = picked[:cap]
    return picked


def main() -> None:
    ap = argparse.ArgumentParser(description="H2 bid/ask re-run (read-only)")
    ap.add_argument("--out", default=str(ROOT / "research" / "h2_spread_results.json"))
    ap.add_argument("--per-category", type=int, default=120)
    ap.add_argument("--min-volume", type=float, default=100)
    ap.add_argument("--min-life-hours", type=float, default=36)
    ap.add_argument("--lookback-hours", type=int, default=72)
    ap.add_argument("--min-hours", type=int, default=24)
    ap.add_argument("--max-pages", type=int, default=0, help="Stop the live scan after this many pages. 0 scans to the end.")
    ap.add_argument("--minute-per-category", type=int, default=40)
    ap.add_argument("--minute-cap", type=int, default=700)
    ap.add_argument("--historical-per-category", type=int, default=12)
    ap.add_argument("--historical-cap", type=int, default=180)
    ap.add_argument("--historical-pages", type=int, default=8)
    ap.add_argument("--skip-historical", action="store_true")
    ap.add_argument("--skip-minutes", action="store_true")
    ap.add_argument("--n-boot", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--live-markets", default="", help="JSON list from a previous scan. Skips the market scan.")
    ap.add_argument("--resume-scan", action="store_true", help="Continue a live scan checkpointed in /tmp/h2_scan_state.json.")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    # Public endpoints only. Do not sign, even if a key is sitting in the environment.
    # Stay under the unpublished unauthenticated limit. A faster pace draws HTTP 429s.
    k = Kalshi(min_interval=0.2, timeout=60, max_attempts=10, authenticate=False)
    meta = {s["ticker"]: s for s in k.series_list()}
    LOG.info("series metadata %s", len(meta))

    if args.live_markets:
        live = json.loads(Path(args.live_markets).read_text())
        scan = {"loaded_from": args.live_markets, "live_markets_kept": len(live)}
        series_volume = {}
        for m in live:
            series_volume[m["series"]] = series_volume.get(m["series"], 0) + m["volume"]
    else:
        live, scan_pack = scan_live(
            k, meta, args.per_category, args.min_volume, args.min_life_hours, args.max_pages, args.resume_scan,
        )
        scan = scan_pack["scan"]
        series_volume = scan_pack["series_volume"]
        cache = Path("/tmp/h2_live_markets.json")
        cache.write_text(json.dumps(live))
        LOG.info("wrote %s", cache)

    hourly, hourly_errors = pull_live_batch(k, live, 60, args.lookback_hours, args.min_hours)
    minute_rows: list[dict] = []
    minute_errors = 0
    minute_markets: list[dict] = []
    if not args.skip_minutes:
        minute_markets = select_minute_markets(hourly, live, args.minute_per_category, args.minute_cap)
        LOG.info("1-minute markets after the hourly screen: %s", len(minute_markets))
        minute_rows, minute_errors = pull_live_batch(k, minute_markets, 1, args.lookback_hours, args.min_hours)

    hist: list[dict] = []
    hist_hourly: list[dict] = []
    hist_minutes: list[dict] = []
    hist_errors = 0
    if not args.skip_historical:
        cutoff_ts = parse_ts(k.historical_cutoff()["market_settled_ts"]) or 0
        hist = historical_markets(
            k, meta, series_volume, args.historical_per_category, args.historical_cap,
            args.min_volume, args.min_life_hours, args.historical_pages, cutoff_ts,
        )
        # Hourly bars first. 1-minute bars only for markets that actually traded under 10c
        # in the decision window, which is the same screen as the live tier.
        h_rows, h_err = pull_historical_bars(k, hist, 60, args.lookback_hours, args.min_hours)
        hist_minute_markets = select_minute_markets(
            h_rows, hist, args.historical_per_category, args.historical_cap
        )
        LOG.info("historical 1-minute markets after the hourly screen: %s", len(hist_minute_markets))
        m_rows, m_err = pull_historical_bars(k, hist_minute_markets, 1, args.lookback_hours, args.min_hours)
        hist_hourly, hist_minutes = h_rows, m_rows
        hist_errors = h_err + m_err

    live_minutes = minute_rows
    report = {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "unit": "dollars per contract (0.01 = one cent)",
        "decision_window_hours_before_close": [args.min_hours, args.lookback_hours],
        "price_band": "under 10 cents",
        "seed": args.seed,
        "n_boot": args.n_boot,
        "fee": "direct-member taker fee on the NO price, 100-contract centicent rounding, via prlib.fees",
        "kill_rule": "The gap is smaller than the fee plus half the spread. An edge is supported only when the event-clustered 95% interval for the net lies entirely above zero.",
        "sample": {
            **scan,
            "minute_markets": len(minute_markets),
            "historical_markets": len(hist),
            "hourly_errors": hourly_errors,
            "minute_errors": minute_errors,
            "historical_errors": hist_errors,
            "live_close_min": iso(min((m["close_ts"] for m in live), default=None)),
            "live_close_max": iso(max((m["close_ts"] for m in live), default=None)),
            "historical_close_min": iso(min((m["close_ts"] for m in hist), default=None)),
            "historical_close_max": iso(max((m["close_ts"] for m in hist), default=None)),
        },
        "verification": {
            "hourly_close_matches_minute_close": verify_hour_against_minute(hourly, live_minutes),
            "note": "Compared the hourly candle's closing bid and ask with the 1-minute candle that ends at the same timestamp, on markets in both pulls.",
        },
        "live_hourly": methods(hourly, args.n_boot, args.seed),
        "live_minute": methods(live_minutes, args.n_boot, args.seed),
        "historical_hourly": methods(hist_hourly, args.n_boot, args.seed) if hist_hourly else None,
        "historical_minute": methods(hist_minutes, args.n_boot, args.seed) if hist_minutes else None,
        "live_minute_by_category": category_table(live_minutes, args.n_boot, args.seed),
        "live_minute_concentration": event_concentration(live_minutes),
    }
    # The headline is a sale at the observed 1-minute bid. The spread is in the
    # bid, so the kill rule's "half spread" is not subtracted a second time.
    headline = report["live_minute"]["sell_at_observed_bid"]
    report["headline"] = {
        "which": "live_minute.sell_at_observed_bid",
        "why": "A taker selling a sub-10c YES hits the bid. The hourly close spread is the comparison, not the cost.",
        **headline,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(_scrub(report), indent=1, allow_nan=False))
    LOG.info("wrote %s", args.out)
    _print_line("HEADLINE sell at 1-min bid", headline)
    _print_line("live minute open+close half", report["live_minute"]["open_and_close_quotes"])
    _print_line("live minute close-only half", report["live_minute"]["hourly_or_bar_close"])
    _print_line("live hourly close-only", report["live_hourly"]["hourly_or_bar_close"])
    _print_line("live hourly open+close", report["live_hourly"]["open_and_close_quotes"])
    if report["historical_minute"]:
        _print_line("hist minute sell at bid", report["historical_minute"]["sell_at_observed_bid"])
        _print_line("hist minute open+close", report["historical_minute"]["open_and_close_quotes"])


def _scrub(obj):
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _scrub(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_scrub(v) for v in obj]
    return obj


def _print_line(label: str, block: dict) -> None:
    if not block or block.get("n_rows") == 0:
        print(f"{label}: no rows")
        return
    def c(x):
        return None if x is None else round(x * 100, 2)
    ci = block.get("net_ci95") or [None, None]
    print(
        f"{label}: net {c(block.get('net'))}c  CI {c(ci[0])} to {c(ci[1])}  "
        f"gap {c(block.get('gap'))}c  fee {c(block.get('avg_fee'))}c  "
        f"half {c(block.get('avg_half_spread'))}c  "
        f"events {block.get('n_events')}  markets {block.get('n_markets')}  "
        f"contracts {block.get('contracts')}  edge {block.get('supports_edge')}"
    )


if __name__ == "__main__":
    main()
