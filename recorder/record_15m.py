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
Every line has "kind" and "recv_ts" (local unix seconds). A status.json
heartbeat sits next to those files so a host can tell the process is alive
between windows.

Books in the 1-second loop are pluggable (`--books rest|ws|auto`). Public
REST is the default and works with no key. `auto` uses the order-book
WebSocket when a read-only key is in the environment, and otherwise stays
on REST. After each window the public live index series is clipped and
saved as kind "index". Several coins are polled together so one slow book
does not consume the second.

Run:
  python -m recorder.record_15m --coins BTC,ETH
  python -m recorder.record_15m --books auto --coins BTC,ETH,SOL --out data/raw/h1
  python -m recorder.record_15m --mode ws --coins BTC,ETH,SOL,XRP,DOGE --5hz
Stop with Ctrl-C. Leave it running on an always-on machine from week one.
See docs/h1-recorder-host.md. Do not run this from GitHub Actions.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import math
import os
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prlib.kalshi import Kalshi, KalshiError  # noqa: E402
from recorder.book_source import WsBookFeed, select_books  # noqa: E402
from recorder.live_index import index_record  # noqa: E402
from recorder.records import decode_record  # noqa: E402
from recorder.status import Heartbeat  # noqa: E402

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
        self.run_id = uuid4().hex

    def quarantine(self, raw: bytes, name: str) -> str:
        path = self.out / "quarantine" / f"{self.run_id}.{uuid4().hex}.{name}"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(raw)
        return str(path.relative_to(self.out))

    def repair_tail(self, path: Path) -> str | None:
        if not path.exists():
            return
        with path.open("r+b") as fh:
            end = fh.seek(0, os.SEEK_END)
            if not end:
                return
            fh.seek(-1, os.SEEK_END)
            if fh.read(1) == b"\n":
                return
            start = end
            while start:
                offset = max(0, start - 8192)
                fh.seek(offset)
                last = fh.read(start - offset).rfind(b"\n")
                start = offset + last + 1 if last >= 0 else offset
                if last >= 0:
                    break
            fh.seek(start)
            tail = fh.read()
            try:
                decode_record(tail)
                valid = True
            except (ValueError, UnicodeError):
                valid = False
            if valid:
                fh.write(b"\n")
            else:
                saved = self.quarantine(tail, "truncated.bin")
                fh.truncate(start)
                print(f"[recorder] preserved malformed tail in {saved}", file=sys.stderr, flush=True)
                return saved
        return None

    def write(self, rec: dict) -> None:
        rec.setdefault("recv_ts", time.time())
        rec.setdefault("run_id", self.run_id)
        stamp = dt.datetime.fromtimestamp(rec["recv_ts"], dt.timezone.utc)
        rec.setdefault("recv_utc", stamp.isoformat(timespec="microseconds"))
        day = stamp.strftime("%Y-%m-%d")
        with self.lock:
            if day != self.day:
                if self.fh:
                    self.fh.close()
                path = self.out / f"{day}.{self.mode}.jsonl"
                quarantined = self.repair_tail(path)
                self.fh = path.open("a", buffering=1, encoding="utf-8")
                self.day = day
                if quarantined:
                    incident = {key: rec[key] for key in ("run_id", "recv_ts", "recv_utc")}
                    self.fh.write(json.dumps({**incident, "kind": "record_quarantined",
                                              "quarantine": quarantined}) + "\n")
                    self.count += 1
            self.fh.write(json.dumps(rec, separators=(",", ":")) + "\n")
            self.count += 1

    def close(self) -> None:
        with self.lock:
            if self.fh:
                self.fh.close()


def parse_ts(s: str) -> float:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def wait_until(timestamp: float) -> bool:
    """Wait for a UTC deadline, rechecking wall time after a suspend or clock adjustment."""
    while (remaining := timestamp - time.time()) > 0:
        if STOP.wait(min(1, remaining)):
            return True
    return STOP.is_set()


def current_markets(k: Kalshi, coins: list[str], after: float = 0.0, on_error=None) -> dict[str, dict]:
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
            if on_error is not None:
                on_error(c, e)
            continue
        eligible = []
        for market in ms:
            try:
                close = parse_ts(market["close_time"])
                if not isinstance(market["ticker"], str):
                    raise ValueError("invalid ticker")
            except (KeyError, TypeError, ValueError, AttributeError):
                if on_error is not None:
                    on_error(c, KalshiError("invalid market metadata", "invalid_payload"))
                continue
            if close > max(after, time.time()):
                eligible.append((close, market))
        if eligible:
            _, m = min(eligible, key=lambda pair: pair[0])
            m["_coin"] = c
            out[m["ticker"]] = m
    return out


def market_meta(m: dict) -> dict:
    keep = ("ticker", "event_ticker", "open_time", "close_time", "floor_strike", "strike_type",
            "price_level_structure", "rules_primary")
    return {"kind": "market", "coin": m.get("_coin"), **{k: m.get(k) for k in keep}}


# ----------------------------------------------------------------- spot proxy
def request_failure(sink: Sink, error) -> dict:
    if isinstance(error, KalshiError):
        details = {"reason": error.reason, "error": str(error)}
        if error.raw is not None:
            details["quarantine"] = sink.quarantine(error.raw, "response.bin")
        return details
    reason = "timeout" if isinstance(error, requests.Timeout) else "network_error"
    return {"reason": reason, "error": type(error).__name__}


def spot_request(s: requests.Session, sink: Sink, url: str, **params) -> dict:
    start = time.monotonic()
    try:
        response = s.get(url, params=params, timeout=2)
    except requests.RequestException as e:
        return {"recv_ts": time.time(), "request_seconds": time.monotonic() - start,
                **request_failure(sink, e)}
    info = {"recv_ts": time.time(), "request_seconds": time.monotonic() - start}
    try:
        info["raw"] = response.json()
    except ValueError:
        info["quarantine"] = sink.quarantine(response.content, "spot-response.bin")
        info["reason"] = "invalid_payload"
    if not response.ok:
        info["reason"] = f"http_{response.status_code}"
    return info


def midpoint(bid, ask) -> float:
    bid, ask = float(bid), float(ask)
    if not (0 < bid <= ask and math.isfinite(ask)):
        raise ValueError("invalid bid or ask")
    return (bid + ask) / 2


def spot_loop(sink: Sink, coins: list[str]) -> None:
    with requests.Session() as session:
        session.headers["User-Agent"] = "prediction-research/0.1"
        collect_spot(session, sink, coins)


def collect_spot(session, sink: Sink, coins: list[str]) -> None:
    pairs = ",".join(KRAKEN[c] for c in coins)
    slot = math.ceil(time.time())
    while not wait_until(slot):
        if time.time() >= slot + 1:
            next_slot = math.ceil(time.time())
            sink.write({"kind": "spot_gap", "coins": coins, "from_slot": slot,
                        "until_slot": next_slot, "reason": "schedule_overrun"})
            slot = next_slot
            continue
        kraken = spot_request(session, sink, "https://api.kraken.com/0/public/Ticker", pair=pairs)
        for coin in coins:
            sources = {
                "kraken": kraken.copy(),
                "coinbase": spot_request(session, sink, f"https://api.exchange.coinbase.com/products/{COINBASE[coin]}/ticker"),
            }
            for name, source in sources.items():
                if "reason" in source:
                    continue
                raw = source["raw"]
                try:
                    if name == "coinbase":
                        source["mid"] = midpoint(raw["bid"], raw["ask"])
                        source["source_ts"] = raw.get("time")
                        source["source_ts_kind"] = "last_trade"
                    else:
                        prices = next(raw["result"][key] for key in KRAKEN_KEYS[coin] if key in raw["result"])
                        source["mid"] = midpoint(prices["b"][0], prices["a"][0])
                except (KeyError, TypeError, ValueError, IndexError, StopIteration):
                    source["reason"] = "missing_or_invalid_quote"
            values = [source["mid"] for source in sources.values() if "mid" in source]
            sink.write({"kind": "spot", "coin": coin, "t": slot, "scheduled_ts": slot,
                        "recv_ts": max(source["recv_ts"] for source in sources.values()),
                        "benchmark": "spot_proxy", "sources": sources,
                        "coinbase": sources["coinbase"].get("mid"), "kraken": sources["kraken"].get("mid"),
                        "proxy": sum(values) / len(values) if values else None})
        slot += 1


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
def poll_book(k: Kalshi, sink: Sink, market: dict, slot: float, close: float) -> None:
    ticker = market["ticker"]
    context = {"ticker": ticker, "coin": market["_coin"], "scheduled_ts": slot,
               "source": "kalshi_rest", "depth": market["_depth"]}
    started_at = time.time()
    start = time.monotonic()
    try:
        raw = k.get(f"/markets/{ticker}/orderbook", depth=market["_depth"])
    except KalshiError as e:
        sink.write({"kind": "book_gap", **context, "request_started_ts": started_at,
                    "request_seconds": time.monotonic() - start,
                    "recv_ts": k.response_received_at or time.time(), **request_failure(sink, e)})
        return
    received = k.response_received_at or time.time()
    duration = time.monotonic() - start
    book = raw.get("orderbook_fp") if isinstance(raw, dict) else None
    fields = ("yes_dollars", "no_dollars")
    valid = isinstance(book, dict) and all(name in book for name in fields)
    if valid:
        try:
            valid = all(isinstance(level, (list, tuple)) and len(level) >= 2
                        and all(math.isfinite(float(value)) for value in level[:2])
                        for name in fields for level in book[name] or [])
            valid = valid and all(book[name] is None or isinstance(book[name], list) for name in fields)
        except (TypeError, ValueError):
            valid = False
    timing = {"recv_ts": received, "request_started_ts": started_at,
              "request_seconds": duration}
    if not valid or received >= close:
        sink.write({"kind": "book_gap", **context, **timing, "raw": raw,
                    "reason": "invalid_payload" if not valid else "received_after_close"})
        return
    sink.write({"kind": "book", **context, **timing, "raw": raw,
                "source_ts": raw.get("ts_ms") or raw.get("ts") or book.get("ts_ms") or book.get("ts"),
                "secs_to_close": close - received, "yes": book["yes_dollars"] or [],
                "no": book["no_dollars"] or []})


def write_sampled_book(sink: Sink, market: dict, slot: float, close: float, yes, no, source: str) -> None:
    received = time.time()
    context = {"ticker": market["ticker"], "coin": market["_coin"], "scheduled_ts": slot,
               "source": source, "depth": market["_depth"]}
    timing = {"recv_ts": received, "request_started_ts": slot, "request_seconds": 0.0}
    if received >= close:
        sink.write({"kind": "book_gap", **context, **timing, "reason": "received_after_close"})
        return
    sink.write({"kind": "book", **context, **timing, "secs_to_close": close - received, "yes": yes, "no": no})


def sample_market(client, sink: Sink, market: dict, slot: float, close: float, feed=None) -> None:
    """One slot for one market. A WebSocket snapshot wins; otherwise public REST."""
    levels = None
    if feed is not None and not getattr(feed, "disabled", False):
        try:
            levels = feed.levels(market["ticker"])
        except Exception as error:
            print(f"[warn] ws book {market['ticker']}: {type(error).__name__}", file=sys.stderr)
            levels = None
    if levels is not None:
        write_sampled_book(sink, market, slot, close, levels[0], levels[1], "kalshi_ws")
        return
    poll_book(client, sink, market, slot, close)


def _close_client(client) -> None:
    session = getattr(client, "s", None)
    close = getattr(session, "close", None)
    if close:
        close()


def capture_index(sink: Sink, markets: dict, close: float, client_factory=None) -> None:
    """Save the public live series for each event. Failure is a gap, not a crash."""
    client = (client_factory or rest_client)()
    seen = set()
    try:
        for market in markets.values():
            event = market.get("event_ticker")
            coin = market.get("_coin")
            if not event or event in seen:
                if not event:
                    sink.write({"kind": "index_gap", "ticker": market.get("ticker"), "coin": coin,
                                "reason": "missing_event"})
                continue
            seen.add(event)
            try:
                raw = client.get(f"/live_data/events/{event}", range="15min")
                live = raw.get("live_data") if isinstance(raw, dict) else None
                if not isinstance(live, dict):
                    raise KalshiError("live index payload was not an object", "invalid_payload")
                sink.write(index_record(event, coin, market.get("close_time"), close, live))
            except KalshiError as error:
                sink.write({"kind": "index_gap", "event": event, "coin": coin, "ticker": market.get("ticker"),
                            "reason": error.reason})
            except Exception as error:
                print(f"[warn] live index {event}: {type(error).__name__}", file=sys.stderr)
                sink.write({"kind": "index_gap", "event": event, "coin": coin, "ticker": market.get("ticker"),
                            "reason": type(error).__name__})
    finally:
        _close_client(client)


def capture_books(k: Kalshi, sink: Sink, markets: dict, close: float, pre: int,
                  feed=None, client_factory=None) -> None:
    start = close - pre
    for market in markets.values():
        sink.write({**market_meta(market), "raw": {key: value for key, value in market.items() if not key.startswith("_")},
                    "book_start_ts": start, "book_close_ts": close, "expected_book_slots": pre,
                    "benchmark": {"type": "official_settlement", "index_id": CFB_INDEX[market["_coin"]]}})
    first = max(0, min(pre, math.floor(time.time() - start)))
    # One market and no WebSocket feed keeps the original sequential loop, including
    # the per-slot overrun check the coverage tests lock in. Several coins are polled
    # together so one slow book does not push the others out of the second.
    if len(markets) <= 1 and feed is None:
        for i in range(pre):
            slot = start + i
            if wait_until(slot):
                return
            for market in markets.values():
                if i < first or time.time() >= slot + 1:
                    sink.write({"kind": "book_gap", "ticker": market["ticker"], "coin": market["_coin"],
                                "scheduled_ts": slot, "reason": "late_start" if i < first else "schedule_overrun"})
                else:
                    poll_book(k, sink, market, slot, close)
        return
    factory = client_factory or rest_client
    clients = {}
    pool = ThreadPoolExecutor(max_workers=max(1, len(markets)))
    try:
        clients = {ticker: factory() for ticker in markets}
        for i in range(pre):
            slot = start + i
            if wait_until(slot):
                return
            if i < first or time.time() >= slot + 1:
                reason = "late_start" if i < first else "schedule_overrun"
                for market in markets.values():
                    sink.write({"kind": "book_gap", "ticker": market["ticker"], "coin": market["_coin"],
                                "scheduled_ts": slot, "reason": reason})
                continue

            def one(item, slot=slot):
                ticker, market = item
                sample_market(clients[ticker], sink, market, slot, close, feed)

            list(pool.map(one, list(markets.items())))
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        for client in clients.values():
            _close_client(client)


def rest_client() -> Kalshi:
    return Kalshi(authenticate=False, timeout=2, max_attempts=1)


def collect_settlements(sink: Sink, markets: list[dict], close: float, timeout: float) -> None:
    pending = {market["ticker"]: market for market in markets}
    k = rest_client()
    with k.s:
        close_deadline = close + timeout
        deadline = time.monotonic() + max(0, close_deadline - time.time())
        wait_until(close)
        while pending and not STOP.is_set() and time.monotonic() < deadline and time.time() < close_deadline:
            for ticker, market in list(pending.items()):
                if STOP.is_set() or time.monotonic() >= deadline or time.time() >= close_deadline:
                    break
                start = time.monotonic()
                context = {"ticker": ticker, "coin": market["_coin"], "source": "kalshi_rest"}
                try:
                    raw = k.get(f"/markets/{ticker}")
                except KalshiError as e:
                    sink.write({"kind": "settlement_error", **context,
                                "request_seconds": time.monotonic() - start,
                                "recv_ts": k.response_received_at or time.time(), **request_failure(sink, e)})
                    continue
                observed = raw.get("market") if isinstance(raw, dict) else None
                if not isinstance(observed, dict):
                    sink.write({"kind": "settlement_error", **context, "raw": raw, "reason": "invalid_payload",
                                "request_seconds": time.monotonic() - start,
                                "recv_ts": k.response_received_at or time.time()})
                    continue
                result = observed.get("result")
                value = observed.get("expiration_value")
                try:
                    has_value = math.isfinite(float(value))
                except (TypeError, ValueError):
                    has_value = False
                final = result in ("yes", "no") and (observed.get("status") in ("finalized", "settled")
                         or bool(observed.get("settlement_ts")))
                complete = final and has_value
                sink.write({"kind": "result" if final else "settlement_pending",
                            **context, "result": result, "expiration_value": value if has_value else None,
                            "floor_strike": observed.get("floor_strike") or market.get("floor_strike"),
                            "close_time": observed.get("close_time") or market["close_time"],
                            "settlement_ts": observed.get("settlement_ts"), "benchmark": "official_settlement",
                            "index_id": CFB_INDEX[market["_coin"]], "complete": complete, "raw": raw,
                            "request_seconds": time.monotonic() - start, "recv_ts": k.response_received_at or time.time(),
                            "received_after_deadline": (k.response_received_at or time.time()) >= close_deadline})
                if complete:
                    pending.pop(ticker)
            if pending:
                STOP.wait(max(0, min(5, deadline - time.monotonic(), close_deadline - time.time())))
    for ticker, market in pending.items():
        sink.write({"kind": "settlement_incomplete", "ticker": ticker, "coin": market["_coin"],
                    "reason": "interrupted" if STOP.is_set() else "settlement_timeout"})


def run_rest(args, k: Kalshi, sink: Sink) -> int:
    worker_errors = []

    def run_worker(target, *worker_args):
        try:
            target(*worker_args)
        except Exception as error:
            worker_errors.append(error)
            STOP.set()

    spot_worker = threading.Thread(target=run_worker, args=(spot_loop, sink, args.coins))
    spot_worker.start()
    done = 0
    last_close = 0.0
    fetchers: list[threading.Thread] = []
    feed = WsBookFeed.from_env() if getattr(args, "book_source", "rest") == "ws" else None
    status = {"state": "starting", "book_source": getattr(args, "book_source", "rest"),
              "coins": list(args.coins), "windows": 0, "next_close": None}
    heartbeat = Heartbeat(Path(args.out))
    heartbeat.write(**status)

    def beat():
        while not STOP.wait(15):
            heartbeat.write(**status)

    beater = threading.Thread(target=beat, name="h1-heartbeat", daemon=True)
    beater.start()

    def lookup_error(coin, error):
        sink.write({"kind": "discovery_error", "coin": coin, **request_failure(sink, error)})

    try:
        while not STOP.is_set() and (args.windows == 0 or done < args.windows):
            status["state"] = "discovering"
            heartbeat.write(**status)
            mk = current_markets(k, args.coins, after=last_close, on_error=lookup_error)
            waited = 0
            while len(mk) < len(args.coins) and waited < 60 and not STOP.wait(5):
                waited += 5
                mk = current_markets(k, args.coins, after=last_close, on_error=lookup_error)
            if not mk:
                sink.write({"kind": "discovery_gap", "coins": args.coins, "reason": "no_open_market"})
                status["state"] = "waiting"
                heartbeat.write(**status)
                STOP.wait(10)
                continue
            close = min(parse_ts(m["close_time"]) for m in mk.values())
            mk = {t: m for t, m in mk.items() if parse_ts(m["close_time"]) == close}
            for market in mk.values():
                market["_depth"] = args.depth
            last_close = close
            status["state"] = "recording"
            status["next_close"] = dt.datetime.fromtimestamp(close, dt.timezone.utc).isoformat()
            status["windows"] = done
            heartbeat.write(**status)
            print(f"[rest] window closing {status['next_close']}: "
                  f"{', '.join(mk)}; recording from T-{args.pre}s", flush=True)
            if feed is not None and not feed.disabled:
                feed.start(list(mk))
            try:
                capture_books(k, sink, mk, close, args.pre, feed=feed)
            finally:
                if feed is not None:
                    feed.stop()
            if STOP.is_set():
                for market in mk.values():
                    sink.write({"kind": "settlement_incomplete", "ticker": market["ticker"],
                                "coin": market["_coin"], "reason": "interrupted"})
                break
            status["state"] = "settling"
            heartbeat.write(**status)
            if not wait_until(close + 5):
                capture_index(sink, mk, close)
            fetchers = [thread for thread in fetchers if thread.is_alive()]
            worker = threading.Thread(target=run_worker,
                                      args=(collect_settlements, sink, list(mk.values()), close, args.settlement_timeout))
            worker.start()
            fetchers.append(worker)
            done += 1
            status["windows"] = done
        for worker in fetchers:
            worker.join()
    finally:
        status["state"] = "stopped"
        status["windows"] = done
        STOP.set()
        heartbeat.write(**status)
        if feed is not None:
            feed.stop()
        spot_worker.join()
        beater.join(timeout=2)
        for worker in fetchers:
            worker.join()
    if worker_errors:
        raise RuntimeError("REST capture worker failed") from worker_errors[0]
    return done


# ----------------------------------------------------------------- WS mode
async def run_ws(args, k: Kalshi, sink: Sink) -> None:
    import websockets
    from recorder.book_source import signer_for_books

    signer, _why = signer_for_books()
    if not signer:
        sys.exit("ws mode needs a read-only Kalshi key: KALSHI_KEY_ID and "
                 "KALSHI_PRIVATE_KEY_PATH or KALSHI_PRIVATE_KEY (see README).")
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
    ap.add_argument("--depth", type=int, default=10, help="best book levels per side (rest); raise it if 100-contract walks look truncated")
    ap.add_argument("--books", choices=["rest", "ws", "auto"], default="rest",
                    help="1-second book source: public REST, websocket, or websocket when a read-only key is set")
    ap.add_argument("--windows", type=int, default=0, help="stop after N windows (rest); 0 = run forever")
    ap.add_argument("--max-runtime", type=float, help="stop after this many seconds (rest; one-window default: 1500)")
    ap.add_argument("--settlement-timeout", type=float, default=300, help="seconds after close to wait for the result (rest)")
    ap.add_argument("--5hz", dest="fivehz", action="store_true", help="also record the 5Hz index feed (ws)")
    args = ap.parse_args()
    args.coins = [c.strip().upper() for c in args.coins.split(",") if c.strip()]
    bad = [c for c in args.coins if c not in SERIES]
    if bad:
        ap.error(f"unknown coins: {bad}")
    if not args.coins or len(args.coins) != len(set(args.coins)):
        ap.error("--coins needs at least one coin and no duplicates")
    if args.pre <= 0 or args.depth <= 0 or args.windows < 0:
        ap.error("--pre and --depth must be positive and --windows cannot be negative")
    if not math.isfinite(args.settlement_timeout) or args.settlement_timeout <= 0:
        ap.error("--settlement-timeout must be positive and finite")
    if args.max_runtime is None and args.mode == "rest" and args.windows:
        args.max_runtime = 900 * args.windows + args.settlement_timeout + 300
    if args.max_runtime is not None and (args.mode != "rest"
                                          or not math.isfinite(args.max_runtime) or args.max_runtime <= 0):
        ap.error("--max-runtime must be positive and finite and applies to REST only")

    if args.mode == "rest":
        args.book_source, args.book_note = select_books(args.books)
    else:
        args.book_source, args.book_note = "ws", "full websocket stream (order book and CF Benchmarks)"
    print(f"[recorder] {args.book_note}", flush=True)

    sink = Sink(Path(args.out), args.mode)
    STOP.clear()
    reason = "completed"

    def stop(cause):
        nonlocal reason
        if reason == "completed":
            reason = cause
        STOP.set()

    signal.signal(signal.SIGINT, lambda *_: stop("signal"))
    signal.signal(signal.SIGTERM, lambda *_: stop("signal"))
    timer = threading.Timer(args.max_runtime, stop, args=("runtime_limit",)) if args.max_runtime else None
    windows = 0
    k = rest_client() if args.mode == "rest" else Kalshi()
    try:
        sink.write({"kind": "run_start", "mode": args.mode, "coins": args.coins, "pre": args.pre,
                    "depth": args.depth, "books": args.books, "book_source": args.book_source,
                    "book_note": args.book_note, "requested_windows": args.windows,
                    "max_runtime_seconds": args.max_runtime, "settlement_timeout_seconds": args.settlement_timeout})
        print(f"[recorder] run {sink.run_id}", flush=True)
        if timer is not None:
            timer.start()
        if args.mode == "rest":
            windows = run_rest(args, k, sink)
        else:
            asyncio.run(run_ws(args, k, sink))
    except BaseException:
        reason = "error"
        raise
    finally:
        STOP.set()
        if timer is not None:
            timer.cancel()
            if timer.ident is not None:
                timer.join()
        if args.mode == "rest":
            k.s.close()
        sink.write({"kind": "run_end", "reason": reason, "windows": windows})
        sink.close()
        print(f"saved {sink.count} records to {args.out}", flush=True)
    if args.mode == "rest" and args.windows and windows < args.windows:
        sys.exit(f"requested {args.windows} windows, finished {windows}: {reason}")


if __name__ == "__main__":
    main()
