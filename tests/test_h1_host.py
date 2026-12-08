"""Always-on H1 recorder: parallel books, fillability, live index, and the book plug-in."""
import json
import tempfile
import threading
import time
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from prlib.auth import Signer
from prlib.book import Book
from prlib.kalshi import KalshiError
from recorder import analyze, record_15m as r
from recorder.book_source import WsBookFeed, select_books
from recorder.fillability import leading_fill
from recorder.healthcheck import main as health_main
from recorder.live_index import clip_points, settlement_gap
from recorder.records import decode_record
from recorder.status import Heartbeat, is_fresh


def _pem() -> str:
    key = Ed25519PrivateKey.generate()
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def _clear_keys(monkeypatch):
    for name in ("KALSHI_KEY_ID", "KALSHI_PRIVATE_KEY_PATH", "KALSHI_PRIVATE_KEY",
                 "KALSHI_MARKET_DATA_KEY_ID", "KALSHI_MARKET_DATA_PRIVATE_KEY_PATH"):
        monkeypatch.delenv(name, raising=False)


def test_from_env_ignores_pem_text_unless_asked(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("KALSHI_KEY_ID", "test-key")
    monkeypatch.setenv("KALSHI_PRIVATE_KEY", "not a key")
    assert Signer.from_env() is None


def test_from_env_reads_pem_text(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("KALSHI_KEY_ID", "test-key")
    monkeypatch.setenv("KALSHI_PRIVATE_KEY", _pem())
    signer = Signer.from_env(pem_var="KALSHI_PRIVATE_KEY")
    headers = signer.headers("GET", "/trade-api/ws/v2")
    assert headers["KALSHI-ACCESS-KEY"] == "test-key"
    assert "BEGIN" not in headers["KALSHI-ACCESS-SIGNATURE"]


def test_missing_key_keeps_the_public_book(monkeypatch):
    _clear_keys(monkeypatch)
    assert select_books("auto")[0] == "rest"
    assert select_books("ws")[0] == "rest"
    assert select_books("rest")[0] == "rest"
    assert WsBookFeed.from_env() is None


def test_auto_selects_websocket_when_pem_is_set(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("KALSHI_KEY_ID", "test-key")
    monkeypatch.setenv("KALSHI_PRIVATE_KEY", _pem())
    source, note = select_books("auto")
    assert source == "ws"
    assert "REST" in note
    feed = WsBookFeed.from_env()
    feed.ingest({"type": "orderbook_snapshot", "msg": {
        "market_ticker": "T",
        "yes_dollars_fp": [["0.40", "10"]],
        "no_dollars_fp": [["0.55", "5"]],
    }})
    feed.ingest({"type": "orderbook_delta", "msg": {
        "market_ticker": "T", "side": "no", "price_dollars": "0.55", "delta_fp": "-5",
    }})
    feed.ingest({"type": "orderbook_delta", "msg": {
        "market_ticker": "T", "side": "no", "price_dollars": "0.56", "delta_fp": "7",
    }})
    yes, no = feed.levels("T")
    assert yes == [[0.4, 10.0]]
    assert no == [[0.56, 7.0]]


def test_delta_before_snapshot_is_not_a_book():
    feed = WsBookFeed(signer=object())
    feed.ingest({"type": "orderbook_delta", "msg": {
        "market_ticker": "T", "side": "yes", "price_dollars": "0.40", "delta_fp": "1",
    }})
    assert feed.levels("T") is None


def test_sample_uses_websocket_levels_and_falls_back():
    class Feed:
        def __init__(self, levels):
            self._levels = levels
            self.disabled = False

        def levels(self, ticker):
            return self._levels

    class Client:
        response_received_at = None
        calls = 0

        def get(self, path, **params):
            self.calls += 1
            self.response_received_at = time.time()
            return {"orderbook_fp": {"yes_dollars": [["0.2", "3"]], "no_dollars": []}}

    market = {"ticker": "KXBTC15M-test", "_coin": "BTC", "_depth": 10}

    class Sink:
        def __init__(self):
            self.records = []

        def write(self, record):
            self.records.append(record)

    sink = Sink()
    close = time.time() + 30
    client = Client()
    r.sample_market(client, sink, market, time.time(), close, Feed(([["0.40", "10"]], [["0.50", "4"]])))
    assert client.calls == 0
    assert sink.records[-1]["source"] == "kalshi_ws"
    assert sink.records[-1]["kind"] == "book"
    r.sample_market(client, sink, market, time.time(), close, Feed(None))
    assert client.calls == 1
    assert sink.records[-1]["source"] == "kalshi_rest"


class LockedSink:
    def __init__(self):
        self.records = []
        self.lock = threading.Lock()

    def write(self, record):
        with self.lock:
            self.records.append(record)


def test_two_coins_are_polled_together():
    r.STOP.clear()
    starts = []
    lock = threading.Lock()

    def factory():
        class Client:
            response_received_at = None

            def get(self, path, **params):
                with lock:
                    starts.append(time.monotonic())
                time.sleep(0.4)
                self.response_received_at = time.time()
                return {"orderbook_fp": {"yes_dollars": [["0.40", "10"]], "no_dollars": [["0.40", "10"]]}}

            s = SimpleNamespace(close=lambda: None)

        return Client()

    now = time.time()
    close = now + 0.9
    markets = {}
    for coin in ("BTC", "ETH"):
        ticker = f"KX{coin}15M-a"
        markets[ticker] = {
            "ticker": ticker, "_coin": coin, "_depth": 10, "event_ticker": f"KX{coin}15M-E",
            "close_time": "2026-12-06T21:45:00Z", "floor_strike": 1,
        }
    sink = LockedSink()
    started = time.monotonic()
    r.capture_books(object(), sink, markets, close, 1, client_factory=factory)
    elapsed = time.monotonic() - started
    books = [rec for rec in sink.records if rec["kind"] == "book"]
    assert len(books) == 2
    assert max(starts) - min(starts) < 0.2
    assert elapsed < 0.75


def test_live_index_is_clipped_and_failures_are_gaps():
    close = 1_700_000_000.0
    points = [
        {"t": (close - 1000) * 1000, "v": 1},
        {"t": (close - 10) * 1000, "v": 2},
        {"t": (close + 1) * 1000, "v": 3.5},
    ]
    kept = clip_points(points, close, pre=180, post=15)
    assert [point["v"] for point in kept] == [2, 3.5]
    assert settlement_gap(kept, 3, maturity_ts_ms=(close + 1) * 1000) == pytest.approx(0.5)

    class Client:
        def __init__(self, payload):
            self.payload = payload

        def get(self, path, **params):
            assert path == "/live_data/events/KXBTC15M-E"
            assert params["range"] == "15min"
            if isinstance(self.payload, Exception):
                raise self.payload
            return self.payload

        s = SimpleNamespace(close=lambda: None)

    market = {"ticker": "KXBTC15M-T", "_coin": "BTC", "event_ticker": "KXBTC15M-E",
              "close_time": "2026-12-06T21:45:00Z"}
    sink = LockedSink()
    r.capture_index(sink, {"KXBTC15M-T": market}, close,
                    client_factory=lambda: Client({"live_data": {"details": {"timeseries": points, "coin": "BTC"}}}))
    record = sink.records[-1]
    assert record["kind"] == "index"
    assert record["point_count"] == 2
    decode_record(json.dumps(record).encode())

    r.capture_index(sink, {"KXBTC15M-T": market}, close,
                    client_factory=lambda: Client(KalshiError("slow", "timeout")))
    assert sink.records[-1]["kind"] == "index_gap"
    assert sink.records[-1]["reason"] == "timeout"


def test_no_ask_on_the_leading_side():
    book = Book.from_api({"yes_dollars": [], "no_dollars": [["0.10", "5"]]})
    missing = leading_fill(book, "no", 100)
    present = leading_fill(book, "yes", 100)
    assert missing["no_ask"] is True
    assert present["no_ask"] is False
    assert present["best_ask"] == pytest.approx(0.9)
    assert present["filled"] == 5

    close = 1_700_000_000
    lines = []
    for i, t in enumerate(range(close - 120, close + 1)):
        lines.append({"kind": "spot", "coin": "BTC", "t": t, "proxy": 110 + (0.5 if i % 2 == 0 else -0.5),
                      "recv_ts": t})
    lines.append({"kind": "market", "ticker": "KXBTC15M-T", "coin": "BTC", "event_ticker": "E",
                  "close_time": "2023-11-14T22:13:20Z"})
    # 1700000000 == 2023-11-14T22:13:20Z
    lines.append({"kind": "result", "ticker": "KXBTC15M-T", "coin": "BTC", "result": "yes",
                  "expiration_value": "110", "floor_strike": 100, "close_time": "2023-11-14T22:13:20Z"})
    lines.append({"kind": "book", "ticker": "KXBTC15M-T", "coin": "BTC", "recv_ts": close - 30,
                  "yes": [["0.40", "100"]], "no": []})
    lines.append({"kind": "book", "ticker": "KXBTC15M-T", "coin": "BTC", "recv_ts": close - 20,
                  "yes": [["0.40", "20"]], "no": [["0.05", "250"]]})
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sample.jsonl"
        path.write_text("".join(json.dumps(line) + "\n" for line in lines))
        df = analyze.panel([path], size=100, window=60)
    assert len(df) == 2
    assert set(df.no_ask) == {True, False}
    _windows, verdict = analyze.summarize(df, edge=0.01)
    assert verdict["windows"] == 1
    assert verdict["no_ask_samples"] == 1
    assert verdict["no_ask_share"] == pytest.approx(0.5)
    assert verdict["windows_with_no_ask"] == 1
    assert verdict["windows_unfillable"] == 0


def test_recorder_help_offers_the_book_source():
    import subprocess
    import sys

    proc = subprocess.run([sys.executable, "-m", "recorder.record_15m", "--help"],
                          capture_output=True, text=True, check=False)
    assert proc.returncode == 0
    assert "--books" in proc.stdout
    assert "auto" in proc.stdout


def test_heartbeat_goes_stale(tmp_path):
    beat = Heartbeat(tmp_path)
    beat.write(state="waiting", book_source="rest")
    assert is_fresh(tmp_path, max_age=180)
    updated = json.loads((tmp_path / "status.json").read_text())["updated"]
    assert not is_fresh(tmp_path, max_age=180, now=updated + 181)
    assert health_main([str(tmp_path)]) == 0
    assert health_main([str(tmp_path / "missing")]) == 1
