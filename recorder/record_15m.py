"""H1 recorder for Kalshi 15-minute crypto markets.

Two modes:

  rest (default, no account needed)
      Every second in the last --pre seconds of each window, saves the Kalshi
      order book for each coin's open 15-minute market. All the time, saves a
      one-second spot proxy (mean of Coinbase and Kraken mid prices) so the
      settlement average and volatility can be estimated. After close, saves
      the official result and expiration_value, which also measures how far
      the proxy sits from CF Benchmarks' RTI.

  ws (needs a Kalshi API key; see README)
      Opens the authenticated WebSocket and saves every raw message from
      `orderbook_delta` (full-depth book, every change) and `cfbenchmarks_value`
      (the real RTI, ~1/s, including Kalshi's own running final-minute
      average). Add --5hz for the 5Hz index feed. Results still come from REST.

Output: one JSONL file per UTC day under --out, e.g.
  data/raw/h1/2026-12-03.rest.jsonl
Every line has "kind" and "recv_ts" (local unix seconds).

Run:
  python -m recorder.record_15m --coins BTC,ETH
  python -m recorder.record_15m --mode ws --coins BTC,ETH,SOL,XRP,DOGE --5hz
Stop with Ctrl-C. Leave it running on an always-on machine from week one.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prlib.kalshi import Kalshi, KalshiError  # noqa: E402

SERIES = {c: f"KX{c}15M" for c in ("BTC", "ETH", "SOL", "XRP", "DOGE")}
CFB_INDEX = {"BTC": "BRTI", "ETH": "ETHUSD_RTI", "SOL": "SOLUSD_RTI", "XRP": "XRPUSD_RTI", "DOGE": "DOGEUSD_RTI"}
COINBASE = {c: f"{c}-USD" for c in SERIES}
KRAKEN = {"BTC": "XBTUSD", "ETH": "ETHUSD", "SOL": "SOLUSD", "XRP": "XRPUSD", "DOGE": "XDGUSD"}
# Kraken answers with its own pair names; accept either form.
KRAKEN_KEYS = {"BTC": ("XXBTZUSD", "XBTUSD"), "ETH": ("XETHZUSD", "ETHUSD"), "SOL": ("SOLUSD",),
               "XRP": ("XXRPZUSD", "XRPUSD"), "DOGE": ("XDGUSD", "XXDGZUSD")}

STOP = threading.Event()


class Sink:
    """Thread-safe JSONL writer that rotates by UTC day."""

    def __init__(self, out: Path, mode: str) -> None:
        self.out, self.mode = out, mode
        self.out.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.day, self.fh = None, None
        self.count = 0

    def write(self, rec: dict) -> None:
        rec.setdefault("recv_ts", time.time())
        day = dt.datetime.fromtimestamp(rec["recv_ts"], dt.timezone.utc).strftime("%Y-%m-%d")
        with self.lock:
            if day != self.day:
                if self.fh:
                    self.fh.close()
                self.fh = open(self.out / f"{day}.{self.mode}.jsonl", "a", buffering=1)
                self.day = day
            self.fh.write(json.dumps(rec, separators=(",", ":")) + "\n")
            self.count += 1

    def close(self) -> None:
        with self.lock:
            if self.fh:
                self.fh.close()


def parse_ts(s: str) -> float:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def current_markets(k: Kalshi, coins: list[str], after: float = 0.0) -> dict[str, dict]:
    """The next-closing open 15-minute market for each coin, keyed by ticker.

    Markets closing at or before `after` are skipped, so a window that has just
    closed (but is still listed as open for a few seconds) is never recorded twice.
    """
    out = {}
    for c in coins:
        try:
            ms = list(k.markets(series_ticker=SERIES[c], status="open", limit=5, max_pages=1))
        except KalshiError as e:
            print(f"[warn] market lookup {c}: {e}", file=sys.stderr)
            continue
        ms = [m for m in ms if parse_ts(m["close_time"]) > max(after, time.time())]
        ms.sort(key=lambda m: m["close_time"])
        if ms:
            m = ms[0]
            m["_coin"] = c
            out[m["ticker"]] = m
    return out


def market_meta(m: dict) -> dict:
    keep = ("ticker", "event_ticker", "open_time", "close_time", "floor_strike", "strike_type",
            "price_level_structure", "rules_primary")
    return {"kind": "market", "coin": m.get("_coin"), **{k: m.get(k) for k in keep}}


# ----------------------------------------------------------------- spot proxy
def spot_loop(sink: Sink, coins: list[str]) -> None:
    s = requests.Session()
    s.headers["User-Agent"] = "prediction-research/0.1"
    kr_pairs = ",".join(KRAKEN[c] for c in coins)
    next_t = int(time.time()) + 1
    while not STOP.is_set():
        delay = next_t - time.time()
        if delay > 0:
            time.sleep(delay)
        t0 = time.time()
        kr = {}
        try:
            r = s.get("https://api.kraken.com/0/public/Ticker", params={"pair": kr_pairs}, timeout=2)
            res = r.json().get("result") or {}
            for c in coins:
                for key in KRAKEN_KEYS[c]:
                    if key in res:
                        v = res[key]
                        kr[c] = (float(v["b"][0]) + float(v["a"][0])) / 2
                        break
        except Exception:
            pass
        for c in coins:
            cb = None
            try:
                r = s.get(f"https://api.exchange.coinbase.com/products/{COINBASE[c]}/ticker", timeout=2)
                j = r.json()
                cb = (float(j["bid"]) + float(j["ask"])) / 2
            except Exception:
                pass
            vals = [v for v in (cb, kr.get(c)) if v]
            sink.write({"kind": "spot", "coin": c, "t": next_t, "coinbase": cb, "kraken": kr.get(c),
                        "proxy": sum(vals) / len(vals) if vals else None, "recv_ts": t0})
        next_t += 1
        if time.time() > next_t:  # fell behind; skip ahead rather than burst
            next_t = int(time.time()) + 1


# ----------------------------------------------------------------- results
def fetch_results(k: Kalshi, sink: Sink, markets: list[dict]) -> None:
    pending = {m["ticker"]: m for m in markets}
    deadline = time.time() + 300
    while pending and time.time() < deadline and not STOP.is_set():
        time.sleep(5)
        for t in list(pending):
            try:
                m = k.market(t)
            except Exception as e:  # network blips must not kill the thread
                print(f"[warn] result lookup {t}: {e}", file=sys.stderr, flush=True)
                continue
            if m.get("result"):
                sink.write({"kind": "result", "ticker": t, "coin": pending[t].get("_coin"),
                            "result": m["result"], "expiration_value": m.get("expiration_value"),
                            "floor_strike": m.get("floor_strike"), "close_time": m.get("close_time"),
                            "settlement_ts": m.get("settlement_ts")})
                pending.pop(t)
    for t in pending:
        print(f"[warn] no result yet for {t}", file=sys.stderr)


# ----------------------------------------------------------------- REST mode
def run_rest(args, k: Kalshi, sink: Sink) -> None:
    th = threading.Thread(target=spot_loop, args=(sink, args.coins), daemon=True)
    th.start()
    done = 0
    last_close = 0.0
    fetchers: list[threading.Thread] = []
    while not STOP.is_set() and (args.windows == 0 or done < args.windows):
        mk = current_markets(k, args.coins, after=last_close)
        # The next window's markets are listed a few seconds after the last one
        # closes, and not always for every coin at once. Wait up to 60s for all.
        waited = 0
        while len(mk) < len(args.coins) and waited < 60 and not STOP.is_set():
            time.sleep(5)
            waited += 5
            mk = current_markets(k, args.coins, after=last_close)
        if not mk:
            time.sleep(10)
            continue
        close = min(parse_ts(m["close_time"]) for m in mk.values())
        mk = {t: m for t, m in mk.items() if parse_ts(m["close_time"]) == close}
        last_close = close
        for m in mk.values():
            sink.write(market_meta(m))
        start = close - args.pre
        print(f"[rest] window closing {dt.datetime.fromtimestamp(close, dt.timezone.utc):%Y-%m-%d %H:%M} UTC: {', '.join(mk)}; "
              f"recording from T-{args.pre}s", flush=True)
        while time.time() < start and not STOP.is_set():
            time.sleep(min(1.0, start - time.time()))
        tick = int(time.time())
        while time.time() < close + 3 and not STOP.is_set():
            for t, m in mk.items():
                try:
                    ob = k.orderbook(t, depth=args.depth)
                except KalshiError as e:
                    print(f"[warn] book {t}: {e}", file=sys.stderr)
                    continue
                now = time.time()
                sink.write({"kind": "book", "ticker": t, "coin": m["_coin"], "secs_to_close": round(close - now, 3),
                            "yes": ob.get("yes_dollars") or [], "no": ob.get("no_dollars") or [], "recv_ts": now})
            tick += 1
            time.sleep(max(0.0, tick - time.time()))
        ft = threading.Thread(target=fetch_results, args=(k, sink, list(mk.values())), daemon=True)
        ft.start()
        fetchers.append(ft)
        done += 1
        time.sleep(4)
    for ft in fetchers:  # let the last result lookups finish before exiting
        ft.join(timeout=300)


# ----------------------------------------------------------------- WS mode
async def run_ws(args, k: Kalshi, sink: Sink) -> None:
    import websockets
    from prlib.auth import Signer

    signer = Signer.from_env()
    if not signer:
        sys.exit("ws mode needs KALSHI_KEY_ID and KALSHI_PRIVATE_KEY_PATH (see README).")
    url = os.environ.get("KALSHI_WS", "wss://external-api-ws.kalshi.com/trade-api/ws/v2")
    backoff = 1
    seen_results: set[str] = set()
    while not STOP.is_set():
        try:
            headers = signer.headers("GET", "/trade-api/ws/v2")
            async with websockets.connect(url, additional_headers=headers, max_size=2**24, ping_interval=15) as ws:
                backoff = 1
                mk = current_markets(k, args.coins)
                for m in mk.values():
                    sink.write(market_meta(m))
                chans = ["cfbenchmarks_value"] + (["cfbenchmarks_value_5hz"] if args.fivehz else [])
                await ws.send(json.dumps({"id": 1, "cmd": "subscribe", "params": {
                    "channels": chans, "index_ids": [CFB_INDEX[c] for c in args.coins]}}))
                await ws.send(json.dumps({"id": 2, "cmd": "subscribe", "params": {
                    "channels": ["orderbook_delta"], "market_tickers": list(mk)}}))
                book_sid = None
                cmd_id = 3
                last_refresh = time.time()
                print(f"[ws] connected; books: {', '.join(mk)}", flush=True)
                while not STOP.is_set():
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=5)
                        msg = json.loads(raw)
                        if msg.get("type") == "subscribed" and msg.get("id") == 2:
                            book_sid = (msg.get("msg") or {}).get("sid")
                        sink.write({"kind": "ws", "recv_ts": time.time(), "m": msg})
                    except asyncio.TimeoutError:
                        pass
                    if time.time() - last_refresh > 20:  # pick up each new 15-minute market
                        last_refresh = time.time()
                        new = current_markets(k, args.coins)
                        add = [t for t in new if t not in mk]
                        if add and book_sid:
                            await ws.send(json.dumps({"id": cmd_id, "cmd": "update_subscription", "params": {
                                "sid": book_sid, "action": "add_markets", "market_tickers": add}}))
                            cmd_id += 1
                        for t in add:
                            sink.write(market_meta(new[t]))
                        closed = [mk[t] for t in mk if t not in new and t not in seen_results]
                        if closed:
                            seen_results.update(m["ticker"] for m in closed)
                            threading.Thread(target=fetch_results, args=(k, sink, closed), daemon=True).start()
                        mk.update(new)
        except Exception as e:  # reconnect with exponential backoff
            print(f"[ws] {type(e).__name__}: {e}; reconnecting in {backoff}s", file=sys.stderr, flush=True)
            await asyncio.sleep(backoff)
            backoff = min(60, backoff * 2)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["rest", "ws"], default="rest")
    ap.add_argument("--coins", default="BTC,ETH", help="comma list from BTC,ETH,SOL,XRP,DOGE")
    ap.add_argument("--out", default="data/raw/h1")
    ap.add_argument("--pre", type=int, default=120, help="seconds before close to start saving books (rest)")
    ap.add_argument("--depth", type=int, default=10, help="book levels per side (rest)")
    ap.add_argument("--windows", type=int, default=0, help="stop after N windows (rest); 0 = run forever")
    ap.add_argument("--5hz", dest="fivehz", action="store_true", help="also record the 5Hz index feed (ws)")
    args = ap.parse_args()
    args.coins = [c.strip().upper() for c in args.coins.split(",") if c.strip()]
    bad = [c for c in args.coins if c not in SERIES]
    if bad:
        sys.exit(f"unknown coins: {bad}")

    sink = Sink(Path(args.out), args.mode)
    signal.signal(signal.SIGINT, lambda *_: STOP.set())
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    k = Kalshi()
    try:
        if args.mode == "rest":
            run_rest(args, k, sink)
        else:
            asyncio.run(run_ws(args, k, sink))
    finally:
        STOP.set()
        sink.close()
        print(f"saved {sink.count} records to {args.out}", flush=True)


if __name__ == "__main__":
    main()
