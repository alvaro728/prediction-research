import datetime as dt
import json
import time
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
import requests

from prlib.kalshi import Kalshi, KalshiError
from recorder import analyze, quality, record_15m as r
from recorder.records import read_records


class FakeKalshi:
    def __init__(self, closes):
        self.closes = closes

    def markets(self, series_ticker=None, **_):
        for i, c in enumerate(self.closes):
            ts = dt.datetime.fromtimestamp(c, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            yield {"ticker": f"{series_ticker}-{i}", "close_time": ts}


def test_current_markets_skips_closed_and_previous_window():
    now = time.time()
    k = FakeKalshi([now - 5, now + 300, now + 1200])
    mk = r.current_markets(k, ["BTC"])
    assert list(mk) == ["KXBTC15M-1"]
    # after recording the window closing at now+300, the next pick is now+1200
    mk = r.current_markets(k, ["BTC"], after=now + 300)
    assert list(mk) == ["KXBTC15M-2"]


class Clock:
    def __init__(self, seconds):
        self.seconds = seconds
        self.elapsed = 0

    def time(self):
        return self.seconds

    def monotonic(self):
        return self.elapsed

    def advance(self, seconds):
        self.seconds += seconds
        self.elapsed += seconds

    def wait(self, seconds):
        self.advance(seconds)
        return False

    def is_set(self):
        return False


class MemorySink:
    def __init__(self):
        self.records = []

    def write(self, record):
        self.records.append(record)


@pytest.fixture
def fake_clock(monkeypatch):
    clock = Clock(100.125)
    monkeypatch.setattr(r, "time", clock)
    monkeypatch.setattr(r, "STOP", clock)
    return clock


def btc_market(close=104.125):
    return {"ticker": "KXBTC15M-test", "_coin": "BTC", "_depth": 10,
            "floor_strike": 50_000, "close_time": dt.datetime.fromtimestamp(close, dt.timezone.utc).isoformat()}


def test_book_capture_records_timeout_overrun_and_empty_book(fake_clock):
    class Client:
        response_received_at = None
        calls = 0

        def get(self, path, **params):
            self.calls += 1
            assert path == "/markets/KXBTC15M-test/orderbook"
            assert params == {"depth": 10}
            if self.calls == 1:
                fake_clock.advance(2.25)
                raise KalshiError("read timed out", "timeout")
            fake_clock.advance(0.125)
            self.response_received_at = fake_clock.time()
            return {"orderbook_fp": {"yes_dollars": [], "no_dollars": None}, "ts_ms": 102300}

    sink, market = MemorySink(), btc_market()
    r.capture_books(Client(), sink, {market["ticker"]: market}, 104.125, 5)
    meta, late, timeout, overrun, empty, other = sink.records
    assert meta["expected_book_slots"] == 5
    assert [record["reason"] for record in (late, timeout, overrun)] == [
        "late_start", "timeout", "schedule_overrun"
    ]
    assert timeout["request_seconds"] == 2.25
    assert empty["kind"] == other["kind"] == "book"
    assert empty["yes"] == empty["no"] == []
    assert empty["recv_ts"] == 102.5
    assert empty["source_ts"] == 102300
    assert empty["raw"]["orderbook_fp"]["no_dollars"] is None


def test_book_received_after_close_is_preserved_as_gap(fake_clock):
    raw = {"orderbook_fp": {"yes_dollars": [["0.5", "1"]], "no_dollars": []}}

    class Client:
        response_received_at = None

        def get(self, path, **params):
            fake_clock.advance(1.25)
            self.response_received_at = fake_clock.time()
            return raw

    sink = MemorySink()
    r.poll_book(Client(), sink, btc_market(), 100.125, 101.125)
    assert sink.records[0]["reason"] == "received_after_close"
    assert sink.records[0]["raw"] == raw


def test_spot_proxy_retains_source_times_and_single_source_failure(fake_clock, monkeypatch):
    def wait(seconds):
        fake_clock.advance(seconds)
        return fake_clock.monotonic() > 1

    monkeypatch.setattr(fake_clock, "wait", wait)

    class Session:
        def get(self, url, **kwargs):
            fake_clock.advance(0.0625)
            if "kraken" in url:
                raise requests.Timeout()
            return SimpleNamespace(ok=True, json=lambda: {"bid": "99", "ask": "101", "time": "example-time"})

    sink = MemorySink()
    r.collect_spot(Session(), sink, ["BTC"])
    spot, = sink.records
    assert spot["t"] == 101
    assert spot["recv_ts"] == 101.125
    assert spot["benchmark"] == "spot_proxy"
    assert spot["proxy"] == spot["coinbase"] == 100
    assert spot["kraken"] is None
    assert spot["sources"]["coinbase"]["source_ts"] == "example-time"
    assert spot["sources"]["kraken"]["reason"] == "timeout"
    assert spot["sources"]["kraken"]["request_seconds"] == 0.0625


def test_wall_schedule_rechecks_after_suspend(fake_clock, monkeypatch):
    waits = []

    def sleep_then_suspend(seconds):
        waits.append(seconds)
        fake_clock.advance(seconds)
        if len(waits) == 1:
            fake_clock.seconds += 25  # UTC advances while the monotonic clock pauses.
        return False

    monkeypatch.setattr(fake_clock, "wait", sleep_then_suspend)
    assert not r.wait_until(126.625)
    assert waits == [1, 0.5]
    assert fake_clock.time() == 126.625


@pytest.mark.parametrize("value, expected_kinds", [
    ("50004.01", ["result"]),
    (None, ["result", "settlement_incomplete"]),
])
def test_settlement_preserves_official_values_and_times_out_without_value(fake_clock, monkeypatch, value, expected_kinds):
    class Client:
        s = nullcontext()
        response_received_at = None

        def get(self, path):
            fake_clock.advance(0.125)
            self.response_received_at = fake_clock.time()
            return {"market": {"status": "finalized", "result": "yes",
                               "expiration_value": value, "settlement_ts": "2026-12-06T20:00:04.125Z"}}

    monkeypatch.setattr(r, "rest_client", Client)
    sink = MemorySink()
    r.collect_settlements(sink, [btc_market()], 100.125, 1)
    assert [record["kind"] for record in sink.records] == expected_kinds
    official = sink.records[0]
    assert official["benchmark"] == "official_settlement"
    assert official["index_id"] == "BRTI"
    assert official["expiration_value"] == value
    assert official["complete"] == (value is not None)
    assert official["received_after_deadline"] is False
    if value is None:
        assert sink.records[-1]["reason"] == "settlement_timeout"


def test_settlement_window_expired_before_worker_could_run(fake_clock, monkeypatch):
    class Client:
        s = nullcontext()

        def get(self, path):
            pytest.fail("must not begin settlement requests after the window expires")

    fake_clock.seconds = 500.125
    monkeypatch.setattr(r, "rest_client", Client)
    sink = MemorySink()
    r.collect_settlements(sink, [btc_market()], 100.125, 300)
    assert [record["reason"] for record in sink.records] == ["settlement_timeout"]


def test_sink_quarantines_truncated_tail_without_corrupting_next_record(tmp_path, fake_clock):
    original = tmp_path / "1970-01-01.rest.jsonl"
    broken = b'{"kind":"spot","raw":"\xe2\x82'
    original.write_bytes(b'{"kind":"run_start"}\n' + broken)
    sink = r.Sink(tmp_path, "rest")
    sink.write({"kind": "run_end"})
    sink.close()

    records = list(read_records([original]))
    assert [record["kind"] for record in records] == ["run_start", "record_quarantined", "run_end"]
    assert (tmp_path / records[1]["quarantine"]).read_bytes() == broken
    assert records[-1]["recv_utc"] == "1970-01-01T00:01:40.125000+00:00"


def test_sink_preserves_complete_line_missing_newline(tmp_path, fake_clock):
    original = tmp_path / "1970-01-01.rest.jsonl"
    original.write_bytes(b'{"kind":"run_start"}')
    sink = r.Sink(tmp_path, "rest")
    sink.write({"kind": "run_end"})
    sink.close()
    assert [record["kind"] for record in read_records([original])] == ["run_start", "run_end"]
    assert not (tmp_path / "quarantine").exists()


def test_quality_reports_expected_slots_timing_and_quarantines_bad_lines(tmp_path):
    path = tmp_path / "sample.rest.jsonl"
    records = [
        {"kind": "run_start", "recv_utc": "1970-01-01T00:00:01.500000+00:00"},
        {"kind": "market", "ticker": "test", "coin": "BTC",
         "book_start_ts": 10.0, "book_close_ts": 14.0, "expected_book_slots": 4},
        {"kind": "book", "ticker": "test", "yes": [], "no": [], "scheduled_ts": 10,
         "recv_ts": 10.125, "request_started_ts": 10.0625, "request_seconds": 0.0625},
        {"kind": "book_gap", "ticker": "test", "scheduled_ts": 11,
         "reason": "timeout", "request_started_ts": 11, "request_seconds": 0.25},
        {"kind": "spot", "coin": "BTC", "t": 10, "coinbase": 100, "kraken": None, "proxy": 100,
         "sources": {"coinbase": {"request_seconds": 0.125}, "kraken": {"reason": "timeout"}}},
        {"kind": "spot_gap", "coins": ["BTC"], "from_slot": 11, "until_slot": 12},
        {"kind": "result", "ticker": "test", "result": "yes", "expiration_value": "100.01", "complete": True},
        {"kind": "run_end", "reason": "signal"},
    ]
    bad = b'{"kind":"book"}\n'
    path.write_bytes(bad + b"".join((json.dumps(record, default=str) + "\n").encode() for record in records))

    report = quality.summarize([path], quarantine=tmp_path / "quarantine")
    assert report["malformed_lines_in_input"] == {str(path): 1}
    assert (tmp_path / "quarantine" / "sample.rest.jsonl.1.bin").read_bytes() == bad
    run, = report["runs"]
    window, = run["windows"]
    assert run["book_coverage_pct"] == 25
    assert run["settlements_complete"] == 1
    assert window["missing_book_reasons"] == {"timeout": 1, "interrupted": 2}
    assert window["book_poll_start_lag"]["p95_ms"] == 62.5
    assert window["book_observation_lag"]["p95_ms"] == 125
    assert window["empty_books"] == 1
    assert window["spot_proxy"]["coinbase"]["coverage_pct"] == 25
    assert window["spot_proxy"]["kraken"]["missing_reasons"] == {
        "timeout": 1, "schedule_overrun": 1, "not_attempted": 2
    }


def test_analyzer_uses_receipt_time_for_new_proxy_and_legacy_time_for_old(tmp_path):
    path = tmp_path / "sample.jsonl"
    path.write_text("\n".join([
        '{"kind":"spot","coin":"BTC","t":10,"proxy":50,"recv_ts":10.75,"benchmark":"spot_proxy"}',
        '{"kind":"spot","coin":"ETH","t":10,"proxy":25,"recv_ts":10.75}',
    ]))
    _, _, _, spot, _, _ = analyze.load([path])
    assert spot["BTC"].at(10.5) is None
    assert spot["BTC"].at(10.75) == 50
    assert spot["ETH"].at(10.5) == 25


def test_public_rest_client_never_loads_credentials(monkeypatch):
    def unexpected():
        raise AssertionError("attempted to access credentials")

    monkeypatch.setattr("prlib.auth.Signer.from_env", unexpected)
    with r.rest_client().s:
        pass


def test_single_attempt_kalshi_client_retains_http_errors(monkeypatch):
    client = Kalshi(authenticate=False, max_attempts=1)
    response = SimpleNamespace(status_code=429, content=b"rate limit")
    monkeypatch.setattr(client.s, "get", lambda *args, **kwargs: response)
    with pytest.raises(KalshiError) as raised:
        client.get("/test")
    assert raised.value.reason == "http_429"
    assert raised.value.raw == b"rate limit"
    assert client.response_received_at is not None
