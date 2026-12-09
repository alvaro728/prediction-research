import json
from datetime import datetime, timedelta, timezone

from collectors.h13 import (
    CORE_SERIES,
    H13Collector,
    coverage_report,
    expected_slots,
    f5_ceiling_if_h1_slots_skipped,
    iso_week_bounds,
    market_in_window,
    series_due,
)
from prlib.kalshi import KalshiError
from recorder.record_15m import rest_client
from recorder_h1.limiter import h1_priority


def utc(y, m, d, hh, mm, ss=0):
    return datetime(y, m, d, hh, mm, ss, tzinfo=timezone.utc)


def _market(ticker, bid, ask, close, **extra):
    return {
        "ticker": ticker,
        "yes_bid_dollars": None if bid is None else f"{bid:.4f}",
        "yes_ask_dollars": None if ask is None else f"{ask:.4f}",
        "yes_bid_size_fp": "200",
        "yes_ask_size_fp": "200",
        "close_time": close,
        "status": "open",
        "strike_type": "greater",
        "floor_strike": 54,
        "rules_primary": "settles on the named source",
        **extra,
    }


class FakeKalshi:
    def __init__(self, events, books=None, fail=None):
        self._events = events
        self._books = books or {}
        self.fail = fail
        self.calls = []

    def events(self, **kwargs):
        series = kwargs.get("series_ticker")
        self.calls.append(("events", series, kwargs.get("with_nested_markets"), kwargs.get("status")))
        if self.fail and series in self.fail:
            raise KalshiError("GET /events -> HTTP 429", "http_429")
        return iter(self._events.get(series, []))

    def orderbook(self, ticker, depth=None):
        self.calls.append(("book", ticker))
        return self._books.get(ticker, {"yes_dollars": [["0.4000", "200"]], "no_dollars": [["0.5400", "200"]]})


def test_windows_follow_the_prereg_and_each_markets_close():
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    # Week ending Sunday 6 Dec 2026. Close is 23:59 EST (04:59 UTC Monday).
    # Open is Friday 4 Dec 09:00 EST, not Sunday morning.
    tsaw_close = "2026-12-07T04:59:00Z"
    tsaw = _market("KXTSAW-26DEC06", 0.4, 0.5, tsaw_close)
    before = datetime(2026, 12, 4, 8, 59, 59, tzinfo=ny)
    opened = datetime(2026, 12, 4, 9, 0, 0, tzinfo=ny)
    assert before.astimezone(timezone.utc) == utc(2026, 12, 4, 13, 59, 59)
    assert opened.astimezone(timezone.utc) == utc(2026, 12, 4, 14, 0)
    assert not market_in_window("KXTSAW", tsaw, before)
    assert market_in_window("KXTSAW", tsaw, opened)
    assert series_due("KXTSAW", before) is False
    assert series_due("KXTSAW", opened) is True
    assert series_due("KXTSAW", datetime(2026, 12, 5, 15, 0, tzinfo=ny))  # Saturday
    assert series_due("KXTSAW", datetime(2026, 12, 6, 23, 0, tzinfo=ny))  # Sunday
    assert not market_in_window("KXTSAW", tsaw, datetime(2026, 12, 3, 12, 0, tzinfo=ny))  # Thursday
    assert not market_in_window("KXTSAW", tsaw, utc(2026, 12, 7, 4, 59))  # at close

    # July: 09:00 is EDT (UTC-4), so the same wall time is 13:00 UTC, not 14:00.
    july_close = "2026-07-06T03:59:00Z"  # Sunday 5 Jul 2026 23:59 EDT
    july = _market("KXTSAW-26JUL05", 0.4, 0.5, july_close)
    july_before = datetime(2026, 7, 3, 8, 59, tzinfo=ny)
    july_open = datetime(2026, 7, 3, 9, 0, tzinfo=ny)
    assert july_before.weekday() == 4 and july_open.weekday() == 4
    assert july_open.astimezone(timezone.utc) == utc(2026, 7, 3, 13, 0)
    assert not market_in_window("KXTSAW", july, july_before)
    assert market_in_window("KXTSAW", july, july_open)
    assert market_in_window("KXTSAW", july, datetime(2026, 7, 5, 23, 58, tzinfo=ny))
    assert not market_in_window("KXTSAW", july, datetime(2026, 7, 6, 0, 0, tzinfo=ny))

    # KXTSAD: 05:00 New York on the close's New York date, not the previous afternoon, not until noon.
    tsad_close = "2026-12-07T11:59:00Z"  # 06:59 EST
    assert market_in_window("KXTSAD", _market("KXTSAD-26DEC06", 0.4, 0.5, tsad_close), utc(2026, 12, 7, 10, 0))
    assert not market_in_window("KXTSAD", _market("KXTSAD-26DEC06", 0.4, 0.5, tsad_close), utc(2026, 12, 7, 9, 59))
    assert not market_in_window("KXTSAD", _market("KXTSAD-26DEC06", 0.4, 0.5, tsad_close), utc(2026, 12, 6, 18, 0))
    assert not market_in_window("KXTSAD", _market("KXTSAD-26DEC06", 0.4, 0.5, tsad_close), utc(2026, 12, 7, 11, 59))

    # KXHIGHNY: 10:00 EST, including in July when 10:00 EDT is earlier.
    high_close = "2026-07-05T05:00:00Z"  # 01:00 EDT
    high = _market("KXHIGHNY-26JUL04-T80", 0.4, 0.5, high_close)
    assert not market_in_window("KXHIGHNY", high, utc(2026, 7, 4, 14, 59))
    assert market_in_window("KXHIGHNY", high, utc(2026, 7, 4, 15, 0))
    assert market_in_window("KXHIGHNY", high, utc(2026, 7, 5, 4, 59))
    assert not market_in_window("KXHIGHNY", high, utc(2026, 7, 5, 5, 0))

    # Winter close 01:00 EST is 06:00 UTC, still inside, and 10:00 EST is 15:00 UTC.
    winter_close = "2026-12-07T06:00:00Z"
    winter = _market("KXHIGHNY-26DEC06-T54", 0.4, 0.5, winter_close)
    assert not market_in_window("KXHIGHNY", winter, utc(2026, 12, 6, 14, 59))
    assert market_in_window("KXHIGHNY", winter, utc(2026, 12, 6, 15, 0))
    assert market_in_window("KXHIGHNY", winter, utc(2026, 12, 7, 5, 59))
    assert not market_in_window("KXHIGHNY", winter, utc(2026, 12, 7, 6, 0))

    # KXRAIN Los Angeles uses Pacific standard time, not Eastern.
    lax_close = "2026-12-07T09:00:00Z"  # 01:00 PST
    lax = _market("KXRAIN-26DEC06-LAX", 0.4, 0.5, lax_close)
    assert not market_in_window("KXRAIN", lax, utc(2026, 12, 6, 17, 59))
    assert market_in_window("KXRAIN", lax, utc(2026, 12, 6, 18, 0))

    # KXYTVIEWSW: Monday after the proxy publication, through close. Not the prior Sunday.
    yt_close = "2026-12-08T15:00:00Z"
    yt = _market("KXYTVIEWSW-KAT26DEC06-21.0M", 0.4, 0.5, yt_close)
    assert not market_in_window("KXYTVIEWSW", yt, utc(2026, 12, 6, 18, 0))
    assert market_in_window("KXYTVIEWSW", yt, utc(2026, 12, 7, 5, 0))
    assert not market_in_window("KXYTVIEWSW", yt, utc(2026, 12, 8, 15, 0))
    assert "KXYTVIEWSW" in CORE_SERIES


def test_skipping_h1_slots_fails_f5_and_iso_weeks_are_utc():
    # The 140/900 skip is per quarter-hour, so a longer KXTSAW window does not
    # change the ceiling. The one-per-second non-H1 cap is unchanged too.
    assert f5_ceiling_if_h1_slots_skipped() < 0.95
    assert f5_ceiling_if_h1_slots_skipped() == (900 - 140) / 900
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    # Friday 4 Dec 2026 00:00 through Monday 7 Dec 00:00 New York.
    # Due time is Friday 09:00 through Sunday 24:00: 63 hours, 15s polls.
    start = datetime(2026, 12, 4, 0, 0, tzinfo=ny)
    end = datetime(2026, 12, 7, 0, 0, tzinfo=ny)
    slots = expected_slots("KXTSAW", start, end)
    assert len(slots) == 63 * 3600 // 15
    assert slots[0] == datetime(2026, 12, 4, 9, 0, tzinfo=ny).timestamp()
    hour = expected_slots("KXTSAW", datetime(2026, 12, 4, 8, 0, tzinfo=ny), datetime(2026, 12, 4, 10, 0, tzinfo=ny))
    assert len(hour) == 3600 // 15
    assert not series_due("KXTSAW", datetime(2026, 12, 4, 8, 59, tzinfo=ny))
    start, end = iso_week_bounds(utc(2026, 12, 6, 18, 0))
    assert start == utc(2026, 11, 30, 0, 0)
    assert end - start == timedelta(days=7)
    assert start.weekday() == 0


def test_poll_uses_events_and_rotates_books_without_calling_a_market_qualified(tmp_path):
    moment = utc(2026, 12, 6, 18, 7, 30)
    assert series_due("KXHIGHNY", moment)
    assert not h1_priority(moment.timestamp(), pre=120, grace=20)
    close = "2026-12-07T06:00:00Z"
    good = _market("KXHIGHNY-26DEC06-T54", 0.40, 0.46, close)
    crossed = _market("KXHIGHNY-26DEC06-T60", 0.70, 0.40, close)
    fake = FakeKalshi({"KXHIGHNY": [{"event_ticker": "KXHIGHNY-26DEC06", "markets": [good, crossed]}]})
    collector = H13Collector(fake, tmp_path, series=("KXHIGHNY",), clock=lambda: moment.timestamp())
    rows = collector.poll_once(moment.timestamp())
    assert fake.calls[0][0] == "events"
    assert fake.calls[0][2] == "true"
    tobs = [row for row in rows if row["kind"] == "tob"]
    assert len(tobs) == 2
    assert all(row["qualified"] is None and row["filled_in"] is False for row in tobs)
    crossed_row = next(row for row in tobs if row["ticker"].endswith("T60"))
    assert crossed_row["crossed"] is True and crossed_row["breaks_episode"] is True
    assert crossed_row["yes_bid_dollars"] == 0.70 and crossed_row["yes_ask_dollars"] == 0.40
    assert [row["kind"] for row in rows].count("book") == 1
    assert ("book", "KXHIGHNY-26DEC06-T60") not in fake.calls
    beat = next(row for row in rows if row["kind"] == "heartbeat")
    assert beat["ok"] is True and beat["polled"] is True and beat["breaks_episode"] is True


def test_h1_window_still_polls_top_of_book_and_skips_full_books(tmp_path):
    moment = utc(2026, 12, 6, 18, 14, 30)
    assert h1_priority(moment.timestamp(), pre=120, grace=20)
    assert series_due("KXHIGHNY", moment)
    close = "2026-12-07T06:00:00Z"
    fake = FakeKalshi({"KXHIGHNY": [{"event_ticker": "KXHIGHNY-26DEC06",
                                     "markets": [_market("KXHIGHNY-26DEC06-T54", 0.40, 0.46, close)]}]})
    collector = H13Collector(fake, tmp_path, series=("KXHIGHNY",), clock=lambda: moment.timestamp())
    rows = collector.poll_once(moment.timestamp())
    assert any(call[0] == "events" for call in fake.calls)
    assert not any(call[0] == "book" for call in fake.calls)
    beat = next(row for row in rows if row["kind"] == "heartbeat")
    assert beat["ok"] is True and beat["polled"] is True and beat["yield_mode"] == "tob_only"
    assert beat["n_books"] == 0 and any(row["kind"] == "tob" for row in rows)


def test_api_error_is_logged_and_not_filled(tmp_path):
    moment = utc(2026, 12, 7, 10, 30)
    assert series_due("KXTSAD", moment)
    fake = FakeKalshi({}, fail={"KXTSAD"})
    collector = H13Collector(fake, tmp_path, series=("KXTSAD",), clock=lambda: moment.timestamp())
    rows = collector.poll_once(moment.timestamp())
    assert [row["kind"] for row in rows] == ["heartbeat"]
    assert rows[0]["ok"] is False and "api_error" in rows[0]["break_reasons"]
    assert rows[0]["filled_in"] is False
    assert "429" in rows[0]["error"]


def test_gap_over_45s_breaks_and_is_not_filled_in(tmp_path):
    close = "2026-12-07T06:00:00Z"
    first = utc(2026, 12, 6, 18, 0)
    fake = FakeKalshi({"KXHIGHNY": [{"event_ticker": "KXHIGHNY-26DEC06",
                                     "markets": [_market("KXHIGHNY-26DEC06-T54", 0.4, 0.5, close)]}]})
    clock = {"t": first.timestamp()}
    collector = H13Collector(fake, tmp_path, series=("KXHIGHNY",), clock=lambda: clock["t"])
    collector.poll_once(clock["t"])
    clock["t"] += 60
    rows = collector.poll_once(clock["t"])
    beat = next(row for row in rows if row["kind"] == "heartbeat")
    assert beat["gap_s"] > 45 and "gap" in beat["break_reasons"] and beat["breaks_episode"]
    heartbeats = [json.loads(line) for line in (tmp_path / "heartbeat.jsonl").read_text().splitlines()]
    assert len(heartbeats) == 2


def test_f5_counts_h1_window_polls_in_an_iso_week():
    start = utc(2026, 12, 2, 15, 0)
    end = start + timedelta(hours=2)
    slots = expected_slots("KXHIGHNY", start, end)
    assert slots
    assert any(h1_priority(slot, pre=120, grace=20) for slot in slots)
    beats = [{"kind": "heartbeat", "series": "KXHIGHNY", "ok": True, "polled": True,
              "scheduled_ts": slot, "recv_ts": slot} for slot in slots]
    report = coverage_report(beats, end, series_list=("KXHIGHNY",), installed_at=start)
    assert report["week_kind"] == "iso_utc"
    assert report["week_start_utc"].endswith("T00:00:00Z")
    assert report["series"]["KXHIGHNY"]["coverage_pct"] == 100
    assert report["f5_ceiling_if_h1_slots_skipped_pct"] < 95


def test_rest_client_is_still_the_public_one_shot_recorder():
    client = rest_client()
    assert client.signer is None
    assert client.timeout == 2
    assert client.max_attempts == 1
    client.s.close()
