"""Read-only Kalshi market data collection with a durable Parquet archive."""

from __future__ import annotations

import argparse
import asyncio
from decimal import Decimal
import json
import logging
import math
from pathlib import Path
import re
import signal
import time
from uuid import uuid4

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from marketdata.export_e1 import iso_ns, source_time, SECOND
from marketdata.journal import open_journal, publish
from marketdata.kalshi_stream import BOOK_MESSAGES, BidBook, CHANNELS, MarketStream, StreamGap, number
from prlib.auth import Signer
from prlib.kalshi import Kalshi, KalshiError

LOG = logging.getLogger(__name__)
REST = "https://external-api.kalshi.com/trade-api/v2"
WS = "wss://external-api-ws.kalshi.com/trade-api/ws/v2"
WS_PATH = "/trade-api/ws/v2"
TICKER = re.compile(r"[A-Za-z0-9_.-]{1,160}")
FINAL = {"finalized", "settled"}
INVALID_TRADE = (ValueError, KeyError, TypeError)


def market_time(market, key):
    value = iso_ns(market.get(key))
    return value / SECOND if value is not None else None


def final(market):
    return market.get("status") in FINAL


class Collector:
    def __init__(self, args, client, journal):
        self.args, self.client, self.journal = args, client, journal
        self.stop = asyncio.Event()
        self.active = frozenset()
        self.watched = {ticker: json.loads(meta) for ticker, meta in
                        journal.db.execute("SELECT ticker, metadata FROM watched")}
        self.trade_due = 0.0
        self.recovery_span = {}
        self.last_book_receipt = {}
        self.cutoff = None
        self.cutoff_due = 0.0

    def note(self, kind, reason, **fields):
        self.journal.append({"kind": kind, "reason": reason, **fields})
        LOG.warning("%s: %s %s", kind, reason, fields)

    async def get(self, path, **params):
        data = await asyncio.to_thread(self.client.get, path, **params)
        if not isinstance(data, dict):
            raise KalshiError(f"invalid object at {path}", "invalid_payload")
        return data, self.client.response_received_at_ns

    async def pages(self, path, key, **params):
        cursor = None
        seen = set()
        for _ in range(self.args.max_pages):
            data, receipt = await self.get(path, cursor=cursor, limit=1000, **params)
            rows = data.get(key)
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise KalshiError(f"invalid {key} page", "invalid_payload")
            yield rows, receipt
            cursor = data.get("cursor")
            if not cursor:
                return
            if not isinstance(cursor, str) or cursor in seen:
                raise KalshiError(f"invalid or repeated cursor at {path}", "pagination_gap")
            seen.add(cursor)
        raise KalshiError(f"page cap reached at {path}", "pagination_gap")

    def remember(self, market, receipt):
        ticker = market["ticker"]
        old = self.watched.get(ticker)
        if market != old:
            self.journal.append({
                "kind": "market", "ticker": ticker, "source": "kalshi_rest",
                **{key: market.get(key) for key in (
                    "event_ticker", "open_time", "close_time", "rules_primary", "floor_strike",
                    "strike_type", "price_level_structure",
                )},
                "raw": market,
            }, receipt)
        if final(market) and (not old or not final(old) or any(
            market.get(key) != old.get(key) for key in ("result", "expiration_value", "settlement_value_dollars", "settlement_ts")
        )):
            self.journal.append({
                "kind": "result", "ticker": ticker, "source": "kalshi_rest", "raw": {"market": market},
                "result": market.get("result"), "expiration_value": market.get("expiration_value"),
                "settlement_ts": market.get("settlement_ts"), "complete": bool(market.get("result")),
            }, receipt)
        self.watched[ticker] = market
        self.journal.remember(market)

    async def market(self, ticker):
        try:
            page, receipt = await self.get(f"/markets/{ticker}")
        except KalshiError as exc:
            if exc.reason != "http_404":
                raise
            page, receipt = await self.get(f"/historical/markets/{ticker}")
        current = page.get("market")
        if not isinstance(current, dict) or current.get("ticker") != ticker:
            raise KalshiError("market response identity mismatch", "invalid_payload")
        return current, receipt

    async def discover(self):
        now = time.time()
        candidates = {}
        for ticker in self.args.ticker:
            try:
                result, receipt = await self.market(ticker)
                self.remember(result, receipt)
                if self.is_open(result, now):
                    candidates[ticker] = result, receipt
            except KalshiError as exc:
                self.note("discovery_error", exc.reason, ticker=ticker)
                previous = self.watched.get(ticker)
                if previous and ticker in self.active and self.is_open(previous, now):
                    candidates[ticker] = previous, None

        discovery_failed = False
        for series in self.args.series:
            try:
                async for markets, receipt in self.pages("/markets", "markets", series_ticker=series,
                                                         status="open", mve_filter="exclude"):
                    for market in markets:
                        ticker = market.get("ticker")
                        if isinstance(ticker, str) and TICKER.fullmatch(ticker) and self.is_open(market, now):
                            candidates[ticker] = market, receipt
            except KalshiError as exc:
                discovery_failed = True
                self.note("discovery_error", exc.reason, series=series)
        if discovery_failed:
            for ticker in self.active:
                previous = self.watched[ticker]
                if self.is_open(previous, now):
                    candidates.setdefault(ticker, (previous, None))

        prioritized = sorted(candidates, key=lambda t: (t not in self.args.ticker,
                           market_time(candidates[t][0], "close_time"), t))
        selected = frozenset(prioritized[:self.args.max_markets])
        for ticker in sorted(selected):
            market, receipt = candidates[ticker]
            if receipt is not None:
                self.remember(market, receipt)
        if self.active != selected:
            self.journal.append({"kind": "selection_changed", "active": sorted(selected)})
            LOG.info("watchlist: %s", ", ".join(sorted(selected)))
        self.active = selected

    @staticmethod
    def is_open(market, now):
        try:
            close = market_time(market, "close_time")
        except (TypeError, ValueError):
            return False
        return close is not None and close > now and market.get("status") in {"active", "open"}

    async def settlements(self):
        now = time.time()
        for ticker, market in list(self.watched.items()):
            if self.stop.is_set():
                return
            if final(market) or self.is_open(market, now) or market.get("status") in {"initialized", "unopened"}:
                continue
            try:
                updated, receipt = await self.market(ticker)
                self.remember(updated, receipt)
            except KalshiError as exc:
                self.note("settlement_error", exc.reason, ticker=ticker)

    async def books(self):
        for ticker in sorted(self.active):
            if self.stop.is_set():
                return
            if not self.is_open(self.watched[ticker], time.time()):
                continue
            try:
                page, receipt = await self.get(f"/markets/{ticker}/orderbook", depth=self.args.depth)
                book = page.get("orderbook_fp")
                if not isinstance(book, dict) or not {"yes_dollars", "no_dollars"} <= book.keys():
                    raise StreamGap("invalid REST order book")
                yes, no = book["yes_dollars"], book["no_dollars"]
                top = BidBook(yes, no).top()
                previous = self.last_book_receipt.get(ticker)
                limit = max(2 * self.args.poll_interval, self.args.poll_interval + 5) * SECOND
                if previous is not None and receipt is not None and receipt - previous > limit:
                    self.note("book_gap", "poll_interval_exceeded", ticker=ticker, source="kalshi_rest",
                              previous_received_at_ns=previous, resumed_at_ns=receipt)
                if receipt is not None:
                    self.last_book_receipt[ticker] = receipt
                self.journal.append({"kind": "book", "ticker": ticker, "source": "kalshi_rest",
                                     "depth": self.args.depth, "yes": yes or [], "no": no or [],
                                     "raw": page, **top}, receipt)
            except (KalshiError, StreamGap) as exc:
                self.note("book_gap", exc.reason if isinstance(exc, KalshiError) else str(exc),
                          ticker=ticker, source="kalshi_rest")

    def trade(self, raw, ticker, receipt, source, **fields):
        if (raw.get("ticker") or raw.get("market_ticker")) != ticker:
            raise ValueError("trade market identity mismatch")
        yes, no, quantity = map(number, (raw.get("yes_price_dollars"), raw.get("no_price_dollars"), raw.get("count_fp")))
        if not 0 <= yes <= 1 or not 0 <= no <= 1 or quantity <= 0:
            raise ValueError("invalid trade price or size")
        timestamp, _ = source_time(raw, iso_field="ts", millis_field="ts_ms", kind="trade")
        if timestamp is None and iso_ns(raw.get("created_time")) is None:
            raise ValueError("missing exchange trade timestamp")
        record = {
            "kind": "trade", "ticker": ticker, "source": source, "raw": raw,
            "yes_price": yes, "no_price": no, "quantity": quantity,
            "taker_side": raw.get("taker_outcome_side") or raw.get("taker_side"),
            **fields,
        }
        return self.journal.trade(record, receipt)

    async def trades(self):
        now = time.time()
        if self.cutoff is None or time.monotonic() >= self.cutoff_due:
            try:
                data, _ = await self.get("/historical/cutoff")
                cutoff = iso_ns(data.get("trades_created_ts"))
                if cutoff is None:
                    raise ValueError("missing trade cutoff")
                self.cutoff = cutoff // SECOND
                self.cutoff_due = time.monotonic() + 3600
            except (KalshiError, ValueError, TypeError):
                self.note("trade_gap", "trade_cutoff_unavailable")
                return
        end = int(now) - 2
        # Retain a coverage obligation for selected and retired markets across restart.
        for ticker in sorted(self.watched):
            if self.stop.is_set():
                return
            close = market_time(self.watched[ticker], "close_time")
            if ticker not in self.active and not close:
                continue
            through = self.journal.cursor(ticker, end - self.args.trade_lookback)
            target = min(end, math.ceil(close) + 5) if close else end
            span = self.recovery_span.get(ticker, 300)
            stop_at = min(target, through + span)
            if stop_at <= through:
                continue
            start = max(0, through - 5)
            duplicates = 0
            try:
                routes = [("/markets/trades", "kalshi_rest")]
                if stop_at < self.cutoff:
                    routes = [("/historical/trades", "kalshi_historical")]
                elif start <= self.cutoff:
                    routes.append(("/historical/trades", "kalshi_historical"))
                for path, source in routes:
                    async for records, receipt in self.pages(path, "trades", ticker=ticker, min_ts=start, max_ts=stop_at):
                        if self.stop.is_set():
                            return
                        for raw in records:
                            try:
                                duplicates += self.trade(raw, ticker, receipt, source) == "duplicate"
                            except INVALID_TRADE as exc:
                                self.journal.append({"kind": "trade_gap", "source": source, "ticker": ticker,
                                                     "reason": str(exc), "raw": raw}, receipt)
                                raise KalshiError("invalid trade in page", "invalid_payload") from exc
                self.journal.db.execute("UPDATE trade_cursors SET through_ts=? WHERE ticker=?", (stop_at, ticker))
                self.recovery_span[ticker] = min(300, 2 * span)
                self.journal.append({"kind": "trade_coverage", "ticker": ticker, "from_ts": start,
                                     "through_ts": stop_at, "duplicate_count": duplicates})
                LOG.info("trades reconciled for %s through %s, %s duplicates", ticker, stop_at, duplicates)
            except KalshiError as exc:
                if exc.reason == "pagination_gap":
                    self.recovery_span[ticker] = max(1, (stop_at - through) // 2)
                self.note("trade_gap", exc.reason, ticker=ticker, from_ts=start, through_ts=stop_at,
                          next_window_seconds=self.recovery_span.get(ticker, 300))

    async def maintenance(self):
        refresh_due = 0.0
        while not self.stop.is_set():
            now = time.monotonic()
            if now >= refresh_due:
                await self.discover()
                await self.settlements()
                refresh_due = now + self.args.refresh_interval
            if self.args.transport == "rest":
                await self.books()
            if now >= self.trade_due:
                self.trade_due = now + self.args.trade_interval
                await self.trades()
            await pause(self.stop, self.args.poll_interval)

    async def stream_session(self, signer, selected, epoch):
        stream = MarketStream(selected)
        async with connect(WS, additional_headers=signer.headers("GET", WS_PATH), open_timeout=10,
                           close_timeout=3, ping_interval=15, ping_timeout=10, max_queue=32) as ws:
            self.journal.append({"kind": "ws_connected", "connection_id": epoch, "active": sorted(selected)})
            for request, channel in CHANNELS.items():
                await ws.send(json.dumps({"id": request, "cmd": "subscribe", "params": {
                    "channels": [channel], "market_tickers": sorted(selected),
                }}))
            deadline = time.monotonic() + 15
            clock_offset = time.time() - time.monotonic()
            while not self.stop.is_set() and self.active == selected:
                if abs(time.time() - time.monotonic() - clock_offset) > 2:
                    raise StreamGap("host suspend or wall clock step during capture")
                if time.monotonic() >= deadline and (len(stream.channels) != len(CHANNELS)
                                                      or selected != stream.books.keys()):
                    raise StreamGap("subscription acknowledgment or initial snapshot timed out")
                try:
                    message = await asyncio.wait_for(ws.recv(), timeout=1)
                except TimeoutError:
                    continue
                receipt = time.time_ns()
                frame = None
                try:
                    frame = json.loads(message, parse_float=Decimal)
                    if not isinstance(frame, dict):
                        raise ValueError("expected message object")
                    event = stream.receive(frame)
                    if event["kind"] == "trade":
                        outcome = self.trade(frame["msg"], event["ticker"], receipt, "kalshi_ws",
                                             connection_id=epoch, sid=event["sid"], seq=event["seq"],
                                             sending_ts_ms=frame.get("sending_ts_ms"))
                        if outcome == "duplicate":
                            self.journal.append({"kind": "ws_duplicate", "ticker": event["ticker"],
                                                 "connection_id": epoch, "sid": event["sid"], "seq": event["seq"],
                                                 "reason": "native_trade_id_duplicate"}, receipt)
                    else:
                        self.journal.append({**event, "connection_id": epoch, "source": "kalshi_ws",
                                             "raw": frame}, receipt)
                except INVALID_TRADE as exc:
                    kind = frame.get("type") if isinstance(frame, dict) else None
                    if isinstance(kind, str) and kind in BOOK_MESSAGES | {"trade", "subscribed", "ok"}:
                        self.journal.append({"kind": "ws_rejected", "connection_id": epoch,
                                             "source": "kalshi_ws", "raw": frame}, receipt)
                    raise StreamGap(str(exc)) from exc

    async def stream(self, signer):
        delay = 1
        while not self.stop.is_set():
            if not self.active:
                await pause(self.stop, 1)
                continue
            selected = self.active
            epoch = uuid4().hex
            started = time.monotonic()
            try:
                await self.stream_session(signer, selected, epoch)
            except (WebSocketException, OSError, TimeoutError, StreamGap) as exc:
                self.note("ws_gap", str(exc) if isinstance(exc, StreamGap) else type(exc).__name__,
                          active=sorted(selected), connection_id=epoch)
                self.trade_due = 0
                if getattr(getattr(exc, "response", None), "status_code", None) in {401, 403}:
                    raise ValueError("Kalshi rejected the market-data WebSocket credentials") from exc
                if time.monotonic() - started >= 30:
                    delay = 1
                await pause(self.stop, delay)
                delay = min(30, delay * 2)
            else:
                self.journal.append({"kind": "ws_disconnected", "connection_id": epoch,
                                     "reason": "shutdown" if self.stop.is_set() else "watchlist_changed",
                                     "active": sorted(selected)})
                self.trade_due = 0
                delay = 1


async def pause(stop, seconds):
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass


async def archive(collector, stop):
    async def drain_one():
        segment = collector.journal.segment()
        if not segment:
            return False
        dataset = await asyncio.to_thread(publish, collector.journal.root, segment)
        collector.journal.published(segment[1], dataset)
        LOG.info("published %s", dataset)
        return True

    due = time.monotonic() + collector.args.segment_interval
    while not stop.is_set():
        collector.journal.db.commit()
        if time.monotonic() >= due or collector.journal.next_id - collector.journal.checkpoint("published") > 10_000:
            await drain_one()
            due = time.monotonic() + collector.args.segment_interval
        await pause(stop, 0.5)
    while await drain_one():
        pass


async def run(collector, signer):
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, collector.stop.set)
    deadline = loop.call_later(collector.args.duration, collector.stop.set) if collector.args.duration else None
    collector.journal.append({"kind": "run_start", "transport": collector.args.transport,
                              "series": collector.args.series, "tickers": collector.args.ticker})
    workers = [asyncio.create_task(collector.maintenance())]
    if signer:
        workers.append(asyncio.create_task(collector.stream(signer)))
    # Shut down the feeds before asking the publisher to drain the final records.
    archive_service = asyncio.Event()
    publisher = asyncio.create_task(archive(collector, archive_service))
    stop = asyncio.create_task(collector.stop.wait())
    errors = []
    try:
        done, _ = await asyncio.wait([*workers, publisher, stop], return_when=asyncio.FIRST_COMPLETED)
        errors = [task.exception() for task in done if task is not stop and not task.cancelled() and task.exception()]
    finally:
        collector.stop.set()
        for task in [*workers, stop]:
            task.cancel()
        results = await asyncio.gather(*workers, stop, return_exceptions=True)
        errors.extend(error for error in results if isinstance(error, Exception) and error not in errors)
        collector.journal.append({"kind": "run_end", "reason": "error" if errors else "completed"})
        collector.journal.db.commit()
        archive_service.set()
        await asyncio.gather(publisher, return_exceptions=True)
        if not publisher.cancelled() and publisher.exception() and publisher.exception() not in errors:
            errors.append(publisher.exception())
        if deadline:
            deadline.cancel()
        for signum in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(signum)
    if errors:
        raise errors[0]
    if collector.journal.data_count == 0:
        raise ValueError("collector ended without recording observations")


def config(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--series", action="append", default=[], help="discover open markets for this series; repeatable")
    parser.add_argument("--ticker", action="append", default=[], help="include an explicit market; repeatable")
    parser.add_argument("--transport", choices=("rest", "ws"), default="rest")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-markets", type=int, default=3)
    parser.add_argument("--max-pages", type=int, default=8)
    parser.add_argument("--depth", type=int, default=10, help="REST snapshot depth")
    parser.add_argument("--poll-interval", type=float, default=5)
    parser.add_argument("--refresh-interval", type=float, default=30)
    parser.add_argument("--trade-interval", type=float, default=20)
    parser.add_argument("--trade-lookback", type=int, default=120, help="initial lookback in seconds")
    parser.add_argument("--segment-interval", type=float, default=60)
    parser.add_argument("--duration", type=float, default=0, help="seconds to run; zero runs until a stop signal")
    args = parser.parse_args(argv)
    if not (args.series or args.ticker) or any(not TICKER.fullmatch(t) for t in args.series + args.ticker):
        parser.error("provide at least one valid --series or --ticker")
    if not 1 <= args.max_markets <= 100 or not 1 <= args.depth <= 100 or args.max_pages < 1 or args.trade_lookback < 1:
        parser.error("invalid market, depth, page, or lookback limit")
    if any(not math.isfinite(value) or value <= 0 for value in (
        args.poll_interval, args.refresh_interval, args.trade_interval, args.segment_interval
    )) or not math.isfinite(args.duration) or args.duration < 0:
        parser.error("invalid interval or duration")
    if len(set(args.ticker)) > args.max_markets:
        parser.error("--max-markets cannot be less than the number of explicit tickers")
    return args


def main():
    args = config()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    signer = None
    try:
        if args.transport == "ws":
            signer = Signer.from_env("KALSHI_MARKET_DATA_KEY_ID", "KALSHI_MARKET_DATA_PRIVATE_KEY_PATH")
            if signer is None:
                raise ValueError("WebSocket mode requires the explicitly configured market-data credential")
        client = Kalshi(base=REST, authenticate=False, min_interval=0.5, max_attempts=3, timeout=4, parse_float=Decimal)
        with client.s, open_journal(args.out) as journal:
            asyncio.run(run(Collector(args, client, journal), signer))
    except (ValueError, OSError, KalshiError) as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
