import json
from datetime import datetime, timedelta, timezone

from collectors.h13 import (
    CORE_SERIES,
    H13Collector,
    NY,
    coverage_report,
    expected_slots,
    in_series_window,
    qualifies,
)
from prlib.kalshi import KalshiError
from recorder.record_15m import rest_client
from recorder_h1.limiter import h1_priority


def utc(y, m, d, hh, mm, ss=0):
    return datetime(y, m, d, hh, mm, ss, tzinfo=timezone.utc)


def test_windows_follow_new_york_including_dst_and_midnight():
    # 2026-12-06 18:07:30 UTC is 13:07:30 EST. High and rain are in; TSA daily is not.
    winter = utc(2026, 12, 6, 18, 7, 30)
    assert in_series_window("KXHIGHNY", winter)
    assert in_series_window("KXRAIN", winter)
    assert in_series_window("KXTSAW", winter)
    assert in_series_window("KXYTVIEWSW", winter)
    assert not in_series_window("KXTSAD", winter)
    # 12:00 ET starts the high window. 11:59 does not. July is EDT (UTC-4).
    assert in_series_window("KXHIGHNY", utc(2026, 7, 4, 16, 0))
    assert not in_series_window("KXHIGHNY", utc(2026, 7, 4, 15, 59))
    # Crosses midnight through the ~01:00 ET close, and stops at 02:00.
    assert in_series_window("KXHIGHNY", utc(2026, 12, 7, 6, 30))
    assert not in_series_window("KXHIGHNY", utc(2026, 12, 7, 7, 0))
    assert "KXYTVIEWSW" in CORE_SERIES


def test_qualification_is_thinner_side_notional():
    assert qualifies(0.40, 0.46, 200, 200, 50)
    assert not qualifies(0.40, 0.46, 10, 200, 50)  # 0.40 * 10 = $4
    assert not qualifies(0.40, 0.40, 500, 500, 50)  # locked, not two-sided
    assert not qualifies(0.50, 0.55, None, 100, 50)
    assert not qualifies(0, 0.55, 100, 100, 50)


class FakeKalshi:
    def __init__(self, markets, books=None, fail=None):
        self._markets = markets
        self._books = books or {}
        self.fail = fail
        self.calls = []

    def markets(self, **kwargs):
        self.calls.append(("markets", kwargs.get("series_ticker")))
        if self.fail and kwargs.get("series_ticker") in self.fail:
            raise KalshiError("GET /markets -> HTTP 429", "http_429")
        return iter(self._markets.get(kwargs.get("series_ticker"), []))

    def orderbook(self, ticker, depth=None):
        self.calls.append(("book", ticker))
        return self._books.get(ticker, {"yes_dollars": [["0.4000", "200"]], "no_dollars": [["0.5400", "200"]]})


def _market(ticker, bid, ask, bid_size, ask_size):
    return {
        "ticker": ticker,
        "event_ticker": "KXHIGHNY-26DEC06",
        "yes_bid_dollars": f"{bid:.4f}",
        "yes_ask_dollars": f"{ask:.4f}",
        "yes_bid_size_fp": str(bid_size),
        "yes_ask_size_fp": str(ask_size),
        "close_time": "2026-12-07T06:00:00Z",
        "status": "open",
    }


def test_poll_writes_tob_heartbeat_and_one_full_book(tmp_path):
    moment = utc(2026, 12, 6, 18, 7, 30)
    assert not h1_priority(moment.timestamp(), pre=120, grace=20)
    markets = {
        "KXHIGHNY": [
            _market("KXHIGHNY-26DEC06-T54", 0.40, 0.46, 200, 200),
            _market("KXHIGHNY-26DEC06-T60", 0.10, 0.20, 10, 10),
        ]
    }
    fake = FakeKalshi(markets)
    collector = H13Collector(fake, tmp_path, series=("KXHIGHNY",), clock=lambda: moment.timestamp())
    rows = collector.poll_once(moment.timestamp())
    kinds = [row["kind"] for row in rows]
    assert kinds.count("tob") == 2
    assert kinds.count("book") == 1
    assert any(row["kind"] == "heartbeat" and row["ok"] and row["n_qualified"] == 1 and row["n_books"] == 1 for row in rows)
    day = "2026-12-06"
    lines = (tmp_path / "jsonl" / f"{day}.jsonl").read_text().splitlines()
    assert len(lines) >= 3
    beats = [json.loads(line) for line in (tmp_path / "heartbeat.jsonl").read_text().splitlines()]
    assert beats[-1]["series"] == "KXHIGHNY"
    parquet = list((tmp_path / "parquet").rglob("*.parquet"))
    assert parquet, "polars should flush a date/series partition"
    assert (tmp_path / "alive.json").is_file()
    assert (tmp_path / "installed_at").is_file()
    assert ("book", "KXHIGHNY-26DEC06-T54") in fake.calls
    assert ("book", "KXHIGHNY-26DEC06-T60") not in fake.calls


def test_priority_window_yields_without_calling_kalshi(tmp_path):
    moment = utc(2026, 12, 6, 18, 14, 30)
    assert h1_priority(moment.timestamp(), pre=120, grace=20)
    assert in_series_window("KXTSAW", moment)
    fake = FakeKalshi({})
    collector = H13Collector(fake, tmp_path, series=("KXTSAW",), clock=lambda: moment.timestamp())
    rows = collector.poll_once(moment.timestamp())
    assert fake.calls == []
    assert rows[0]["yielded"] is True and rows[0]["ok"] is True


def test_429_is_a_failed_heartbeat(tmp_path):
    moment = utc(2026, 12, 6, 18, 7, 30)
    fake = FakeKalshi({}, fail={"KXTSAD"})
    # 15:07 UTC is 10:07 EST, inside the KXTSAD morning window and outside H1 priority.
    moment = utc(2026, 12, 6, 15, 7, 30)
    assert in_series_window("KXTSAD", moment)
    assert not h1_priority(moment.timestamp(), pre=120, grace=20)
    collector = H13Collector(fake, tmp_path, series=("KXTSAD",), clock=lambda: moment.timestamp())
    rows = collector.poll_once(moment.timestamp())
    assert rows[0]["ok"] is False
    assert "429" in rows[0]["error"]


def test_coverage_excludes_h1_yields_and_flags_a_long_gap():
    start = utc(2026, 12, 2, 18, 0)  # Wednesday afternoon, KXHIGHNY window
    end = start + timedelta(hours=2)
    slots = expected_slots("KXHIGHNY", start, end, pre=120, grace=20)
    assert slots
    assert all(not h1_priority(slot, pre=120, grace=20) for slot in slots)
    beats = [{"kind": "heartbeat", "series": "KXHIGHNY", "ok": True, "yielded": False,
              "scheduled_ts": slot, "recv_ts": slot} for slot in slots]
    report = coverage_report(beats, end, series_list=("KXHIGHNY",), installed_at=start)
    row = report["series"]["KXHIGHNY"]
    assert row["coverage_pct"] == 100
    assert row["fault_over_30min"] is False
    assert row["below_target"] is False

    # Drop the middle 40 minutes of successes. Priority slices inside that hole
    # are not accountable, and what remains is still over 30 minutes.
    hole_lo = start + timedelta(minutes=20)
    hole_hi = hole_lo + timedelta(minutes=40)
    kept = [beat for beat in beats if not (hole_lo.timestamp() <= beat["recv_ts"] <= hole_hi.timestamp())]
    holed = coverage_report(kept, end, series_list=("KXHIGHNY",), installed_at=start)
    assert holed["series"]["KXHIGHNY"]["fault_over_30min"] is True
    assert holed["series"]["KXHIGHNY"]["coverage_pct"] < 100

    # A gap that is only the H1 priority window is not a fault, and those slots
    # are not in the denominator.
    priority_only = [beat for beat in beats if not h1_priority(beat["scheduled_ts"], pre=120, grace=20)]
    same = coverage_report(priority_only, end, series_list=("KXHIGHNY",), installed_at=start)
    assert same["series"]["KXHIGHNY"]["coverage_pct"] == 100
    assert same["series"]["KXHIGHNY"]["fault_over_30min"] is False


def test_install_time_does_not_charge_earlier_hours():
    now = utc(2026, 12, 3, 18, 30)
    report = coverage_report([], now, series_list=("KXTSAW",), installed_at=now - timedelta(seconds=30))
    assert report["series"]["KXTSAW"]["expected"] < 5
    assert report["series"]["KXTSAW"]["fault_over_30min"] is False
    assert report["series"]["KXTSAW"]["below_target"] is False


def test_rest_client_is_still_the_public_one_shot_recorder():
    client = rest_client()
    assert client.signer is None
    assert client.timeout == 2
    assert client.max_attempts == 1
    client.s.close()
