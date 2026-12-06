import asyncio
import json
import sqlite3
import time
from decimal import Decimal

import duckdb
import pytest

from marketdata import kalshi_collect as c
from marketdata.journal import open_journal, publish
from marketdata.kalshi_stream import MarketStream, StreamGap
from marketdata.query_capture import open_capture
from prlib.kalshi import KalshiError

TICKER = "KXTEST-ONE"
OTHER = "KXTEST-TWO"
SOURCE_MS = 1_796_588_880_521


def ack(channel="orderbook_delta", sid=10):
    return {"id": 1 if channel == "orderbook_delta" else 2, "type": "subscribed",
            "msg": {"channel": channel, "sid": sid}}


def snap(seq=2, ticker=TICKER, yes=None, no=None):
    return {"type": "orderbook_snapshot", "sid": 10, "seq": seq, "sending_ts_ms": SOURCE_MS,
            "msg": {"market_ticker": ticker, "clock": 90,
                    "yes_dollars_fp": [["0.4000", "2.00"]] if yes is None else yes,
                    "no_dollars_fp": [["0.5000", "3.00"]] if no is None else no}}


def delta(seq=3, ticker=TICKER, size="-1.50", price="0.4000", side="yes"):
    return {"type": "orderbook_delta", "sid": 10, "seq": seq,
            "msg": {"market_ticker": ticker, "side": side, "clock": 91,
                    "price_dollars": price, "delta_fp": size, "ts_ms": SOURCE_MS}}


def sample_trade(ticker=TICKER, trade_id="fill-1"):
    return {"trade_id": trade_id, "ticker": ticker, "yes_price_dollars": "0.4200",
            "no_price_dollars": "0.5800", "count_fp": "3.21", "taker_outcome_side": "yes",
            "created_time": "2026-12-06T20:28:00.521141527Z", "is_block_trade": False}


def rows(journal):
    return [json.loads(record) for (record,) in journal.db.execute("SELECT record FROM events ORDER BY id")]


def test_exact_book_tracks_interleaved_markets_and_replacement_snapshots():
    stream = MarketStream([TICKER, OTHER])
    stream.receive(ack())
    stream.receive(ack("trade", 11))
    first = stream.receive(snap())
    assert first["best_yes_ask"] == Decimal("0.5")
    stream.receive(snap(3, OTHER))
    trade = stream.receive({"type": "trade", "sid": 11, "seq": 27,
                            "msg": {"market_ticker": TICKER}})
    assert trade["kind"] == "trade"
    change = stream.receive(delta(4))
    assert change["size_after"] == Decimal("0.50")
    assert stream.receive(delta(4))["kind"] == "ws_duplicate"
    removal = stream.receive(delta(5, size="-0.50"))
    assert removal["best_yes_bid"] is None
    assert stream.books[OTHER].top()["yes_bid_size"] == Decimal("2")
    empty = stream.receive(snap(6, yes=[], no=[]))
    assert empty["best_yes_ask"] is None


@pytest.mark.parametrize(("bad_frame", "error"), [
    (delta(4), "sequence gap"),
    (delta(2), "conflicting or unverified"),
    (delta(3, size="-2.01"), "negative depth"),
    (delta(3, ticker=OTHER), "missing its selected market"),
    ({"type": "trade", "sid": 10, "seq": 3, "msg": {"market_ticker": TICKER}},
     "does not match its subscription"),
])
def test_bad_frames_force_resync(bad_frame, error):
    stream = MarketStream([TICKER])
    stream.receive(ack())
    stream.receive(snap())
    with pytest.raises(StreamGap, match=error):
        stream.receive(bad_frame)


def test_delta_cannot_initialize_book_after_reconnect():
    stream = MarketStream([TICKER])
    stream.receive(ack())
    with pytest.raises(StreamGap, match="before a snapshot"):
        stream.receive(delta())


def test_restart_republishes_frozen_segment_and_preserves_trade_identity(tmp_path):
    args = c.config(["--ticker", TICKER, "--out", str(tmp_path)])
    with open_journal(tmp_path) as journal:
        collector = c.Collector(args, None, journal)
        assert collector.trade(sample_trade(), TICKER, 123_000_000_000, "kalshi_rest") == "accepted"
        original = journal.segment()
        dataset = publish(tmp_path, original)
        # Simulate the process exiting after publication and before updating its watermark.
    with open_journal(tmp_path) as journal:
        collector = c.Collector(args, None, journal)
        assert collector.trade(sample_trade(), TICKER, 124_000_000_000, "kalshi_rest") == "duplicate"
        modified = {**sample_trade(), "count_fp": "2"}
        assert collector.trade(modified, TICKER, 124_000_000_000, "kalshi_rest") == "conflict"
        assert journal.segment() == original
        assert publish(tmp_path, original) == dataset
        journal.published(original[1], dataset)
        assert journal.segment()[:2] == (2, 2)
        assert journal.db.execute("SELECT dataset_version FROM published_segments").fetchone() == (dataset.name,)
    with open_capture(tmp_path) as capture:
        assert capture.execute("SELECT count(*) FROM trades").fetchone() == (1,)
    with duckdb.connect() as db:
        trade = db.read_parquet(str(dataset / "trades.parquet")).fetchone()
        assert trade[1:5] == ("fill-1", Decimal("0.42"), Decimal("0.58"), Decimal("3.21"))
        assert db.execute("SELECT source_ts_ns, received_at_ns FROM read_parquet(?)",
                          [str(dataset / "observations.parquet")]).fetchone() == (
            1_796_588_880_521_141_527, 123_000_000_000,
        )


def test_discovery_books_settlement_and_trade_page_recovery(tmp_path):
    now = time.time()
    def stamp(value):
        from datetime import datetime, timezone
        return datetime.fromtimestamp(value, timezone.utc).isoformat()

    market = {"ticker": TICKER, "status": "active", "close_time": stamp(now + 500), "rules_primary": "source"}
    settled = {"ticker": OTHER, "status": "finalized", "close_time": stamp(now - 50), "result": "no",
               "settlement_ts": stamp(now - 45), "settlement_value_dollars": "0.0000"}

    class Client:
        response_received_at_ns = 1_800_000_000_000_000_000
        fail_page = True

        def get(self, path, **params):
            if path == "/markets":
                assert params["mve_filter"] == "exclude"
                return {"markets": [market]}
            if path == f"/markets/{OTHER}":
                return {"market": settled}
            if path == f"/markets/{TICKER}/orderbook":
                return {"orderbook_fp": {"yes_dollars": [["0.42", "5"]], "no_dollars": []}}
            if path == "/historical/cutoff":
                return {"trades_created_ts": stamp(now - 20)}
            if path == "/markets/trades":
                if params.get("cursor"):
                    if self.fail_page:
                        raise KalshiError("retry", "http_429")
                    return {"trades": [sample_trade(trade_id="fill-2")]}
                return {"trades": [sample_trade()], "cursor": "next"}
            if path == "/historical/trades":
                return {"trades": [{"trade_id": "fill-3", "ticker": params["ticker"],
                                    "yes_price_dollars": "0.4200", "no_price_dollars": "0.5800",
                                    "count_fp": "3.21", "created_time": stamp(now - 60)}]}
            raise AssertionError(path)

    args = c.config(["--series", "KXTEST", "--ticker", OTHER, "--max-markets", "1",
                     "--out", str(tmp_path)])
    with open_journal(tmp_path) as journal:
        client = Client()
        collector = c.Collector(args, client, journal)
        asyncio.run(collector.discover())
        assert collector.active == {TICKER}
        asyncio.run(collector.books())
        asyncio.run(collector.trades())
        start = journal.cursor(TICKER, 0)
        assert start < now - 100
        assert any(r["kind"] == "trade_gap" and r["reason"] == "http_429" for r in rows(journal))
        client.fail_page = False
        asyncio.run(collector.trades())
        assert journal.cursor(TICKER, 0) > start
        results = rows(journal)
        assert len([r for r in results if r["kind"] == "trade" and r["raw"]["trade_id"] == "fill-1"]) == 1
        assert any(r["kind"] == "trade" and r["source"] == "kalshi_historical" for r in results)
        assert any(r["kind"] == "result" and r["ticker"] == OTHER for r in results)
        assert any(r["kind"] == "book" and r["best_yes_bid"] == "0.420000000000000000" for r in results)


def test_websocket_reconnect_uses_new_epoch_and_fresh_snapshot(tmp_path, monkeypatch):
    # Session 1 breaks sequence. A new connection's snapshot establishes a different book.
    sent = []
    sessions = iter([[ack(), ack("trade", 11), snap(), delta(4)],
                     [ack(), ack("trade", 11), snap(2, yes=[["0.20", "5"]]),
                      delta(3, price="0.20", size="-2")]])

    class Connection:
        async def __aenter__(self):
            self.frames = iter(next(sessions))
            return self

        async def __aexit__(self, *exc):
            return False

        async def send(self, payload):
            sent.append(json.loads(payload))

        async def recv(self):
            frame = next(self.frames)
            if frame == delta(3, price="0.20", size="-2"):
                collector.stop.set()
            return json.dumps(frame)

    async def no_wait(*_):
        return None

    monkeypatch.setattr(c, "connect", lambda *_args, **_kwargs: Connection())
    monkeypatch.setattr(c, "pause", no_wait)
    signer = type("Signer", (), {"headers": lambda *_: {"test": "fixture"}})()
    args = c.config(["--ticker", TICKER, "--out", str(tmp_path)])
    with open_journal(tmp_path) as journal:
        collector = c.Collector(args, None, journal)
        collector.active = frozenset([TICKER])
        asyncio.run(collector.stream(signer))
        result = rows(journal)
        snapshots = [r for r in result if r["kind"] == "book"]
        assert len({r["connection_id"] for r in snapshots}) == 2
        assert any(r["kind"] == "ws_gap" and "expected 3, got 4" in r["reason"] for r in result)
        change, = [r for r in result if r["kind"] == "book_delta"]
        assert Decimal(change["size_after"]) == Decimal(3)
        assert change["connection_id"] == snapshots[1]["connection_id"]
        assert collector.trade_due == 0
        segment = journal.segment()
        dataset = publish(tmp_path, segment)
        journal.published(segment[1], dataset)
    with open_capture(tmp_path) as db:
        assert db.execute("""
            SELECT source_seq,source_ts_ns,size_after,best_yes_bid,best_yes_ask
            FROM book_events JOIN observations USING (observation_id) WHERE event_type='delta'
        """).fetchone() == (3, SOURCE_MS * 1_000_000, Decimal(3), Decimal("0.2"), Decimal("0.5"))
    assert [request["params"]["channels"] for request in sent] == [
        ["orderbook_delta"], ["trade"], ["orderbook_delta"], ["trade"],
    ]
    assert all(request["params"]["market_tickers"] == [TICKER] for request in sent)
