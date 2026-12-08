"""Simulation dataset pull: settled Kalshi markets, every public trade, and
one-minute bid/ask candles before close, for a fixed list of series.

  python -m simdata.pull --series-file simdata/series_v1.txt --since 2026-01-01 --out /data/simdata_v1

Public endpoints only (no key, no orders). Resumable: each stage writes Parquet
parts and a done-list, and a restart skips finished markets.

Outputs (per --out):
  markets/part-*.parquet    market metadata and rules, no outcome fields
  outcomes/part-*.parquet   ticker, result, settlement_ts, expiration_value, settlement_value
                            SEALED: do not read rows for H11-H13 holdout markets before the
                            pre-registration lock tag (research/preregistrations/README.md)
  trades/part-*.parquet     trade_id, ticker, created_time, yes/no price, count, taker_side, is_block_trade
  candles/part-*.parquet    1-minute OHLC of trade price and of YES bid and ask, for the last
                            --candle-hours before close (live and historical tiers)
  manifest.json             series, window, counts, cutoff, errors, run times
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prlib.kalshi import Kalshi, KalshiError, f  # noqa: E402

OUTCOME_KEYS = ("result", "settlement_ts", "expiration_value", "settlement_value_dollars")
MARKET_KEYS = ("ticker", "event_ticker", "market_type", "title", "yes_sub_title", "no_sub_title", "strike_type",
               "floor_strike", "cap_strike", "custom_strike", "open_time", "close_time", "created_time",
               "expected_expiration_time", "latest_expiration_time", "occurrence_datetime", "can_close_early",
               "early_close_condition", "volume_fp", "open_interest_fp", "notional_value_dollars",
               "price_level_structure", "rules_primary", "rules_secondary", "status")


def iso(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


class PartWriter:
    def __init__(self, d: Path, flush_rows: int = 200_000):
        self.d, self.rows, self.flush_rows = d, [], flush_rows
        d.mkdir(parents=True, exist_ok=True)
        self.n = len(list(d.glob("part-*.parquet")))

    def add(self, rows: list[dict]) -> None:
        self.rows += rows
        if len(self.rows) >= self.flush_rows:
            self.flush()

    def flush(self) -> None:
        if not self.rows:
            return
        cols = sorted({k for r in self.rows for k in r})
        tbl = pa.table({c: [None if r.get(c) is None else str(r.get(c)) if not isinstance(r.get(c), (int, float, bool)) else r.get(c)
                            for r in self.rows] for c in cols})
        tmp = self.d / f".part-{self.n:05d}.parquet.tmp"
        pq.write_table(tbl, tmp, compression="zstd")
        tmp.rename(self.d / f"part-{self.n:05d}.parquet")
        self.n += 1
        self.rows = []


class Done:
    def __init__(self, p: Path):
        self.p = p
        self.s = set(p.read_text().split()) if p.exists() else set()

    def add_many(self, xs) -> None:
        xs = [x for x in xs if x not in self.s]
        if xs:
            with open(self.p, "a") as fh:
                fh.write("\n".join(xs) + "\n")
            self.s.update(xs)


def stage_markets(k: Kalshi, series: list[str], since: dt.datetime, out: Path, log) -> list[dict]:
    path = out / "market_index.json"
    if path.exists():
        return json.loads(path.read_text())
    mw, ow = PartWriter(out / "markets"), PartWriter(out / "outcomes")
    index = []
    smin = int(since.timestamp())
    for s in series:
        n = 0
        seen = set()
        sources = [("live", lambda: k.markets(series_ticker=s, status="settled", min_close_ts=smin)),
                   ("historical", lambda: k.historical_markets(series_ticker=s))]
        for tier, it in sources:
            try:
                for m in it():
                    if m["ticker"] in seen or not m.get("close_time") or iso(m["close_time"]) < since:
                        continue
                    if m.get("result") not in ("yes", "no"):
                        continue
                    seen.add(m["ticker"])
                    mw.add([{**{x: m.get(x) for x in MARKET_KEYS}, "series_ticker": s, "tier": tier}])
                    ow.add([{"ticker": m["ticker"], **{x: m.get(x) for x in OUTCOME_KEYS}}])
                    index.append({"ticker": m["ticker"], "series": s, "tier": tier, "open_time": m.get("open_time"),
                                  "close_time": m["close_time"]})
                    n += 1
            except KalshiError as e:
                log("error", f"markets {s} {tier}: {e}")
        log("info", f"markets {s}: {n}")
    mw.flush(), ow.flush()
    path.write_text(json.dumps(index))
    return index


def stage_trades(k: Kalshi, index: list[dict], cutoff: float, out: Path, log) -> int:
    done, tw, n_tr, batch = Done(out / "trades.done"), PartWriter(out / "trades"), 0, []
    todo = [m for m in index if m["ticker"] not in done.s]
    for i, m in enumerate(todo):
        close = iso(m["close_time"]).timestamp()
        sources = []
        if iso(m["open_time"]).timestamp() < cutoff:
            sources.append(k.historical_trades)
        if close >= cutoff - 86400:
            sources.append(k.trades)
        seen, rows = set(), []
        try:
            for src in sources:
                for t in src(ticker=m["ticker"]):
                    if t["trade_id"] in seen:
                        continue
                    seen.add(t["trade_id"])
                    rows.append({"trade_id": t["trade_id"], "ticker": t["ticker"], "created_time": t["created_time"],
                                 "yes_price": f(t.get("yes_price_dollars")), "no_price": f(t.get("no_price_dollars")),
                                 "count": f(t.get("count_fp")), "taker_side": t.get("taker_side"),
                                 "is_block_trade": t.get("is_block_trade")})
        except KalshiError as e:
            log("error", f"trades {m['ticker']}: {e}")
            continue
        tw.add(rows)
        n_tr += len(rows)
        batch.append(m["ticker"])
        if len(tw.rows) == 0 or len(batch) >= 2000:  # flushed just now, or a long batch: record progress
            tw.flush()
            done.add_many(batch)
            batch = []
        if (i + 1) % 500 == 0:
            log("info", f"trades {i + 1}/{len(todo)} markets, {n_tr:,} trades this run")
    tw.flush()
    done.add_many(batch)
    return n_tr


def _q(c: dict, side: str, k: str):
    v = (c.get(side) or {}).get(k + "_dollars", (c.get(side) or {}).get(k))
    return f(v, None) if v is not None else None


def stage_candles(k: Kalshi, index: list[dict], cutoff: float, hours: float, out: Path, log) -> int:
    done, cw, n_c, batch = Done(out / "candles.done"), PartWriter(out / "candles"), 0, []
    todo = [m for m in index if m["ticker"] not in done.s]
    for i, m in enumerate(todo):
        close = int(iso(m["close_time"]).timestamp())
        start = max(int(iso(m["open_time"]).timestamp()), close - int(hours * 3600))
        try:
            if close < cutoff:
                cs = k.historical_candlesticks(m["ticker"], start, close, 1)
            else:
                cs = k.candlesticks(m["series"], m["ticker"], start, close, 1)
        except KalshiError as e:
            log("error", f"candles {m['ticker']}: {e}")
            continue
        rows = []
        for c in cs:
            rows.append({"ticker": m["ticker"], "end_period_ts": c.get("end_period_ts"),
                         "volume": f(c.get("volume_fp", c.get("volume"))), "open_interest": f(c.get("open_interest_fp", c.get("open_interest"))),
                         **{f"{side}_{x}": _q(c, side, x) for side in ("yes_bid", "yes_ask", "price") for x in ("open", "high", "low", "close")}})
        cw.add(rows)
        n_c += len(rows)
        batch.append(m["ticker"])
        if len(cw.rows) == 0 or len(batch) >= 2000:
            cw.flush()
            done.add_many(batch)
            batch = []
        if (i + 1) % 500 == 0:
            log("info", f"candles {i + 1}/{len(todo)} markets, {n_c:,} bars this run")
    cw.flush()
    done.add_many(batch)
    return n_c


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--series", action="append", default=[])
    ap.add_argument("--series-file", type=Path)
    ap.add_argument("--since", default="2026-01-01")
    ap.add_argument("--candle-hours", type=float, default=72)
    ap.add_argument("--stages", default="markets,trades,candles")
    ap.add_argument("--min-interval", type=float, default=0.12)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    series = list(a.series)
    if a.series_file:
        series += [s.split("#")[0].strip() for s in a.series_file.read_text().splitlines() if s.split("#")[0].strip()]
    a.out.mkdir(parents=True, exist_ok=True)
    errors = []

    def log(level, msg):
        print(f"{dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')} [{level}] {msg}", flush=True)
        if level == "error":
            errors.append(msg)

    k = Kalshi(min_interval=a.min_interval, authenticate=False, max_attempts=10)
    cutoff_raw = k.historical_cutoff()
    cutoff = iso(cutoff_raw["trades_created_ts"]).timestamp()
    since = dt.datetime.fromisoformat(a.since).replace(tzinfo=dt.timezone.utc)
    t0 = time.time()
    index = stage_markets(k, series, since, a.out, log)
    log("info", f"{len(index)} settled markets")
    stats = {"markets": len(index)}
    st = a.stages.split(",")
    if "trades" in st:
        stats["trades_this_run"] = stage_trades(k, index, cutoff, a.out, log)
    if "candles" in st:
        stats["candle_bars_this_run"] = stage_candles(k, index, cutoff, a.candle_hours, a.out, log)
    man = a.out / "manifest.json"
    prev = json.loads(man.read_text()) if man.exists() else {"runs": []}
    prev.update({"series": series, "since": a.since, "candle_hours": a.candle_hours, "historical_cutoff": cutoff_raw,
                 "source": "Kalshi Trade API v2 public endpoints, no key"})
    prev["runs"].append({"finished": dt.datetime.now(dt.timezone.utc).isoformat(), "seconds": round(time.time() - t0),
                         **stats, "errors": errors[:200], "n_errors": len(errors)})
    man.write_text(json.dumps(prev, indent=2))
    log("info", f"done {stats}, {len(errors)} errors")


if __name__ == "__main__":
    main()
