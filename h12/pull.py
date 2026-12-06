"""Trade puller (pre-registration section 3): public trades per market, live and historical tiers.

Per market the window is [open_time, close_time - 2h): the quote proxy needs the last trade at or before entry
(close_time - 25h), the fill rule needs trades up to the cutoff. Nothing after the cutoff is requested, so the
live event itself, where prices reveal the outcome, is never pulled.

Routing (docs.kalshi.com/getting_started/historical_data): trades created before `trades_created_ts` from
`GET /historical/cutoff` are only on `/historical/trades`, the rest only on `/markets/trades`. A market whose
window straddles the cutoff is read from both and de-duplicated by trade_id. Raw trade payloads are stored
unchanged, one gzip JSONL file per market, written atomically so a rerun resumes at market granularity.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import math
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import ENTRY_OFFSET, FILL_CUTOFF_OFFSET
from .simulate import US, Trade, parse_trade, parse_ts_us


def window_us(open_time: str | None, close_time: str) -> tuple[int | None, int]:
    close = parse_ts_us(close_time)
    return (parse_ts_us(open_time) if open_time else None), close - FILL_CUTOFF_OFFSET // US


def fetch_market_trades(client, ticker: str, open_time: str | None, close_time: str, cutoff_us: int) -> tuple[list[dict], dict]:
    """All raw trades for the market window, both tiers, de-duplicated. Returns (trades, request stats)."""
    lo_us, hi_us = window_us(open_time, close_time)
    lo_us = lo_us if lo_us is not None else hi_us - 90 * 86_400 * 1_000_000   # no open_time: 90 days back
    min_ts, max_ts = math.floor(lo_us / 1e6) - 1, math.ceil(hi_us / 1e6) + 1   # seconds; exact filter is applied later
    seen: dict[str, dict] = {}
    stats = {"requests": 0, "pages": 0, "historical": False, "live": False}
    legs = []
    if lo_us < cutoff_us:
        legs.append(("/historical/trades", "historical", min_ts, min(max_ts, math.ceil(cutoff_us / 1e6) + 1)))
    if hi_us >= cutoff_us:
        legs.append(("/markets/trades", "live", max(min_ts, math.floor(cutoff_us / 1e6) - 1), max_ts))
    for path, name, a, b in legs:
        stats[name] = True
        cursor = None
        while True:
            d = client.get(path, ticker=ticker, min_ts=a, max_ts=b, limit=1000, cursor=cursor)
            stats["requests"] += 1
            stats["pages"] += 1
            for t in d.get("trades") or []:
                seen[t["trade_id"]] = t
            cursor = d.get("cursor")
            if not cursor:
                break
    return list(seen.values()), stats


def market_path(out: Path, ticker: str) -> Path:
    return out / "trades" / f"{ticker}.jsonl.gz"


def write_market(out: Path, ticker: str, trades: list[dict]) -> str:
    p = market_path(out, ticker)
    p.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(json.dumps(t, sort_keys=True) + "\n" for t in sorted(trades, key=lambda t: (t["created_time"], t["trade_id"])))
    tmp = p.with_suffix(".tmp")
    with gzip.open(tmp, "wt") as fh:
        fh.write(body)
    os.replace(tmp, p)
    return hashlib.sha256(body.encode()).hexdigest()


def read_market(out: Path, ticker: str) -> list[Trade] | None:
    p = market_path(out, ticker)
    if not p.exists():
        return None
    with gzip.open(p, "rt") as fh:
        return [parse_trade(json.loads(line)) for line in fh if line.strip()]


def pull_all(make_client, markets: list[dict], cutoff_us: int, out: Path, workers: int = 2, log=print) -> dict:
    """markets: dicts with ticker, open_time, close_time. make_client() builds one client per thread."""
    import threading
    local = threading.local()
    manifest_path = out / "trades_manifest.jsonl"
    out.mkdir(parents=True, exist_ok=True)
    todo = [m for m in markets if not market_path(out, m["ticker"]).exists()]
    log(f"{len(markets) - len(todo)} markets already pulled, {len(todo)} to pull")

    def one(m):
        if not hasattr(local, "c"):
            local.c = make_client()
        trades, st = fetch_market_trades(local.c, m["ticker"], m.get("open_time"), m["close_time"], cutoff_us)
        sha = write_market(out, m["ticker"], trades)
        return {"ticker": m["ticker"], "n_trades": len(trades), "sha256": sha, **st}

    totals = {"markets": 0, "trades": 0, "requests": 0}
    with ThreadPoolExecutor(workers) as ex, manifest_path.open("a") as mf:
        for i, row in enumerate(ex.map(one, todo), 1):
            mf.write(json.dumps(row) + "\n")
            totals["markets"] += 1
            totals["trades"] += row["n_trades"]
            totals["requests"] += row["requests"]
            if i % 200 == 0:
                log(f"  pulled {i}/{len(todo)} markets, {totals['trades']} trades, {totals['requests']} requests")
    return totals
