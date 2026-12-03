"""Pull settled markets and their trades from Kalshi's free public API.

  # settled markets from the last 30 days (live tier), sampled per series
  python -m prlib.pull settled --days 30 --max-per-series 40 --out data/h2/markets.csv.gz

  # one series, including the historical tier (settled before the cutoff)
  python -m prlib.pull settled --series KXBTC15M --days 14 --out data/h1/btc15m_markets.csv.gz

  # every trade for those markets (or only the final N seconds before close)
  python -m prlib.pull trades --markets data/h2/markets.csv.gz --out data/h2/trades.csv.gz
  python -m prlib.pull trades --markets data/h1/btc15m_markets.csv.gz --last-seconds 120 --out data/h1/btc15m_trades.csv.gz

Trades older than the historical cutoff (GET /historical/cutoff) are fetched
from /historical/trades automatically.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prlib.kalshi import Kalshi, f  # noqa: E402

MARKET_FIELDS = ["ticker", "event_ticker", "series_ticker", "category", "title", "yes_sub_title", "strike_type",
                 "floor_strike", "cap_strike", "open_time", "close_time", "settlement_ts", "result",
                 "expiration_value", "volume", "open_interest", "last_price", "fee_type", "fee_multiplier"]
TRADE_FIELDS = ["trade_id", "ticker", "created_time", "yes_price", "no_price", "count", "taker_side", "is_block_trade"]


def iso(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def series_of(event_ticker: str) -> str:
    return (event_ticker or "").split("-")[0]


def open_out(path: str):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return gzip.open(path, "wt", newline="") if path.endswith(".gz") else open(path, "w", newline="")


def cmd_settled(a) -> None:
    k = Kalshi()
    series_meta = {s["ticker"]: s for s in k.series_list()}
    now = int(time.time())
    since = now - int(a.days * 86400)
    params = dict(status="settled", min_settled_ts=since, max_settled_ts=now, mve_filter="exclude")
    series = [s.strip() for s in a.series.split(",")] if a.series else [None]
    rnd = random.Random(a.seed)
    # Streaming per-series reservoir: memory stays bounded even when the
    # all-series query returns millions of strike-ladder markets.
    keep: dict[str, list] = defaultdict(list)
    seen: dict[str, int] = defaultdict(int)

    def take(m: dict) -> None:
        if m.get("result") not in ("yes", "no"):
            return
        key = series_of(m["event_ticker"])
        seen[key] += 1
        bucket = keep[key]
        if not a.max_per_series or len(bucket) < a.max_per_series:
            bucket.append(m)
        else:
            j = rnd.randrange(seen[key])
            if j < a.max_per_series:
                bucket[j] = m

    total = 0
    for s in series:
        n = 0
        for m in k.markets(series_ticker=s, **params):
            take(m)
            n += 1
            total += 1
            if a.limit and n >= a.limit:
                break
            if a.max_scan and total >= a.max_scan:
                break
            if total % 50000 == 0:
                print(f"[settled] scanned {total:,} markets, {len(keep):,} series", file=sys.stderr, flush=True)
        if a.historical and s:
            for m in k.historical_markets(series_ticker=s):
                if m.get("settlement_ts") and iso(m["settlement_ts"]).timestamp() >= since:
                    take(m)
        print(f"[settled] {s or 'all series'}: scanned {total:,}", file=sys.stderr, flush=True)
        if a.max_scan and total >= a.max_scan:
            print(f"[settled] stopped at --max-scan {a.max_scan:,}", file=sys.stderr, flush=True)
            break
    rows = [m for ms in keep.values() for m in ms]
    rows = [m for m in rows if m.get("result") in ("yes", "no")]
    if a.max_markets and len(rows) > a.max_markets:
        rows = random.Random(a.seed).sample(rows, a.max_markets)
    with open_out(a.out) as fh:
        w = csv.DictWriter(fh, fieldnames=MARKET_FIELDS)
        w.writeheader()
        for m in rows:
            st = series_of(m["event_ticker"])
            sm = series_meta.get(st, {})
            w.writerow({
                "ticker": m["ticker"], "event_ticker": m["event_ticker"], "series_ticker": st,
                "category": sm.get("category"), "title": m.get("title"), "yes_sub_title": m.get("yes_sub_title"),
                "strike_type": m.get("strike_type"), "floor_strike": m.get("floor_strike"),
                "cap_strike": m.get("cap_strike"), "open_time": m.get("open_time"), "close_time": m.get("close_time"),
                "settlement_ts": m.get("settlement_ts"), "result": m.get("result"),
                "expiration_value": m.get("expiration_value"), "volume": f(m.get("volume_fp")),
                "open_interest": f(m.get("open_interest_fp")), "last_price": f(m.get("last_price_dollars")),
                "fee_type": sm.get("fee_type"), "fee_multiplier": sm.get("fee_multiplier"),
            })
    print(f"[settled] wrote {len(rows)} markets to {a.out}", file=sys.stderr)


def cmd_trades(a) -> None:
    k = Kalshi()
    cutoff = iso(k.historical_cutoff()["trades_created_ts"]).timestamp()
    op = gzip.open if a.markets.endswith(".gz") else open
    with op(a.markets, "rt") as fh:
        markets = list(csv.DictReader(fh))
    n_tr = 0
    with open_out(a.out) as out:
        w = csv.DictWriter(out, fieldnames=TRADE_FIELDS)
        w.writeheader()
        for i, m in enumerate(markets):
            close = iso(m["close_time"]).timestamp()
            min_ts = int(close - a.last_seconds) if a.last_seconds else None
            max_ts = int(close) + 1 if a.last_seconds else None
            sources = []
            if (min_ts or 0) < cutoff:
                sources.append(k.historical_trades)
            if close >= cutoff - 86400:
                sources.append(k.trades)
            seen = set()
            for src in sources:
                for t in src(ticker=m["ticker"], min_ts=min_ts, max_ts=max_ts):
                    if a.max_trades and len(seen) >= a.max_trades:
                        break
                    if t["trade_id"] in seen:
                        continue
                    seen.add(t["trade_id"])
                    w.writerow({"trade_id": t["trade_id"], "ticker": t["ticker"], "created_time": t["created_time"],
                                "yes_price": f(t.get("yes_price_dollars")), "no_price": f(t.get("no_price_dollars")),
                                "count": f(t.get("count_fp")), "taker_side": t.get("taker_side"),
                                "is_block_trade": t.get("is_block_trade")})
                    n_tr += 1
            if (i + 1) % 100 == 0:
                print(f"[trades] {i + 1}/{len(markets)} markets, {n_tr} trades", file=sys.stderr, flush=True)
    print(f"[trades] wrote {n_tr} trades for {len(markets)} markets to {a.out}", file=sys.stderr)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("settled")
    s.add_argument("--series", default=None, help="comma list of series tickers; default all")
    s.add_argument("--days", type=float, default=30)
    s.add_argument("--historical", action="store_true", help="also read the historical tier (needs --series)")
    s.add_argument("--max-per-series", type=int, default=0, help="random sample cap per series (0 = keep all)")
    s.add_argument("--limit", type=int, default=0, help="stop after this many markets per series query")
    s.add_argument("--max-scan", type=int, default=0, help="stop reading after this many markets (0 = read all)")
    s.add_argument("--max-markets", type=int, default=0, help="random sample cap overall (0 = keep all)")
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--out", required=True)
    t = sub.add_parser("trades")
    t.add_argument("--markets", required=True)
    t.add_argument("--last-seconds", type=int, default=0, help="only trades in the final N seconds before close")
    t.add_argument("--max-trades", type=int, default=0,
                   help="cap per market (newest first, so a cap over-weights late trades; 0 = all)")
    t.add_argument("--out", required=True)
    a = ap.parse_args()
    {"settled": cmd_settled, "trades": cmd_trades}[a.cmd](a)


if __name__ == "__main__":
    main()
