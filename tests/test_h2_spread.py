"""Spread and event-cluster math for the H2 re-run.

The workbench kept only the hourly candle's closing bid and ask. These tests
pin the replacement: both simultaneous quotes, a one-sided book is not a
1c spread, and the interval resamples events rather than rows.
"""
import pytest

from prlib.fees import CENT
from prlib.h2spread import (
    cluster_bootstrap_mean,
    concentration,
    in_decision_window,
    leg_spread,
    no_side_taker_fee,
    pack_candle_batches,
    parse_candle,
    quoted_spread,
    request_periods,
    row_net,
    summarize_rows,
)


def test_close_quote_is_tighter_than_the_bar():
    # Open is 2/8 (6c). The close collapses to 4/5 (1c). The workbench used 1c.
    bid = {"open_dollars": "0.02", "close_dollars": "0.04"}
    ask = {"open_dollars": "0.08", "close_dollars": "0.05"}
    assert quoted_spread(bid, ask, "close") == pytest.approx(0.01)
    assert quoted_spread(bid, ask, "open_close") == pytest.approx(0.035)
    assert quoted_spread(bid, ask, "wider") == pytest.approx(0.06)


def test_empty_bid_is_not_a_one_cent_spread():
    # Kalshi reports a missing bid as 0 and a missing ask as 1.
    assert leg_spread(0.0, 0.01) is None
    assert quoted_spread({"close_dollars": "0"}, {"close_dollars": "0.01"}, "close") is None
    assert quoted_spread({"close_dollars": "0.04"}, {"close_dollars": "1"}, "close") is None
    assert leg_spread(0.05, 0.05) is None  # locked
    assert leg_spread(0.06, 0.04) is None  # crossed


def test_historical_candle_keys_have_no_dollars_suffix():
    bid = {"open": "0.0200", "close": "0.0300"}
    ask = {"open": "0.0500", "close": "0.0600"}
    assert quoted_spread(bid, ask, "open_close") == pytest.approx(0.03)
    assert quoted_spread(bid, ask, "close") == pytest.approx(0.03)


def test_only_the_two_sided_end_counts():
    # Open has no bid. Close is a real 3/6 book. Do not average in a fake open.
    bid = {"open_dollars": "0", "close_dollars": "0.03"}
    ask = {"open_dollars": "0.09", "close_dollars": "0.06"}
    assert quoted_spread(bid, ask, "open_close") == pytest.approx(0.03)
    assert quoted_spread(bid, ask, "close") == pytest.approx(0.03)


def test_selling_at_the_bid_matches_mid_minus_half_spread():
    bid, ask = 0.03, 0.07
    mid, half = 0.05, 0.02
    fee = 0.001
    assert row_net(mid, 0.0, fee, half) == pytest.approx(bid - fee)
    assert row_net(0.04, 1.0, 0.002, 0.01) == pytest.approx(0.04 - 1 - 0.002 - 0.01)


def test_no_side_fee_is_direct_member_not_whole_cent():
    # 3c YES is a 97c NO. 100 contracts, centicent fee $0.2037 -> 0.2037c each.
    assert no_side_taker_fee(0.03) == pytest.approx(0.002037)
    assert no_side_taker_fee(0.03, precision=CENT) == pytest.approx(0.0021)
    assert no_side_taker_fee(0.03, multiplier=0) == 0.0


def test_cluster_interval_does_not_shrink_with_repeated_rows():
    # Two events, opposite means. Copying each event 50 times must not tighten the interval.
    values = [0.10] * 50 + [-0.10] * 50
    weights = [1.0] * 100
    events = ["e1"] * 50 + ["e2"] * 50
    est, lo, hi, n = cluster_bootstrap_mean(values, weights, events, n_boot=2000, seed=7)
    assert n == 2
    assert est == pytest.approx(0.0)
    assert lo <= -0.05 and hi >= 0.05
    rows = [str(i) for i in range(100)]
    _, rlo, rhi, rn = cluster_bootstrap_mean(values, weights, rows, n_boot=2000, seed=7)
    assert rn == 100
    assert (hi - lo) > 4 * (rhi - rlo)


def test_weighted_two_cluster_mean():
    est, lo, hi, n = cluster_bootstrap_mean([1.0, 5.0], [1.0, 3.0], ["a", "b"], n_boot=800, seed=1)
    assert n == 2
    assert est == pytest.approx(4.0)  # (1*1 + 5*3) / 4
    assert lo <= 1.01 and hi >= 4.99


def test_one_cluster_is_not_an_interval():
    est, lo, hi, n = cluster_bootstrap_mean([0.2, 0.4], [1.0, 3.0], ["e", "e"], n_boot=20, seed=1)
    assert n == 1
    assert est == lo == hi == pytest.approx(0.35)


def test_summarize_weights_and_refuses_a_non_positive_interval():
    rows = [
        {"price": 0.04, "y": 0, "vol": 100, "fee": 0.002, "half": 0.01, "event": "e1", "ticker": "a"},
        {"price": 0.04, "y": 1, "vol": 100, "fee": 0.002, "half": 0.01, "event": "e1", "ticker": "a"},
        {"price": 0.02, "y": 0, "vol": 100, "fee": 0.001, "half": 0.02, "event": "e2", "ticker": "b"},
    ]
    s = summarize_rows(rows, "price", "fee", "half", n_boot=500, seed=7)
    assert s["n_rows"] == 3 and s["n_markets"] == 2 and s["n_events"] == 2
    assert s["contracts"] == pytest.approx(300)
    assert s["gap"] == pytest.approx(-0.30)
    assert s["avg_fee"] == pytest.approx(0.005 / 3)
    assert s["avg_half_spread"] == pytest.approx(0.04 / 3)
    assert s["net"] == pytest.approx(-0.315)
    assert s["supports_edge"] is False
    # A sale already at the bid subtracts no extra half-spread.
    sell = [
        {"price": 0.05, "y": 0, "vol": 10, "fee": 0.001, "event": "e1", "ticker": "a"},
        {"price": 0.01, "y": 0, "vol": 10, "fee": 0.001, "event": "e2", "ticker": "b"},
    ]
    t = summarize_rows(sell, "price", "fee", None, n_boot=400, seed=3)
    assert t["avg_half_spread"] == pytest.approx(0.0)
    assert t["net"] == pytest.approx(0.03 - 0.001)
    assert t["supports_edge"] is True  # both events are positive, so the interval stays above zero


def test_concentration_reports_the_dominant_event():
    c = concentration([90, 10], ["big", "small"])
    assert c["top_share"] == pytest.approx(0.9)
    assert c["top"][0]["label"] == "big"


def test_decision_window_is_24_to_72_hours_before_close():
    close = 1_000_000
    assert in_decision_window(close - 24 * 3600, close)
    assert in_decision_window(close - 72 * 3600, close)
    assert not in_decision_window(close - 24 * 3600 + 1, close)
    assert not in_decision_window(close - 73 * 3600, close)


def test_parse_candle_keeps_a_one_sided_bar_and_drops_the_close_of_the_window():
    close = 2_000_000
    bar = {
        "end_period_ts": close - 30 * 3600,
        "volume_fp": "12.50",
        "price": {"mean_dollars": "0.0400"},
        "yes_bid": {"open_dollars": "0.02", "close_dollars": "0.03"},
        "yes_ask": {"open_dollars": "0.06", "close_dollars": "0.05"},
    }
    row = parse_candle(bar, close)
    assert row["two_sided"] is True
    assert row["vol"] == pytest.approx(12.5)
    assert row["mean"] == pytest.approx(0.04)
    assert row["spread_close"] == pytest.approx(0.02)
    assert row["spread_avg"] == pytest.approx(0.03)  # open 4c, close 2c
    assert row["bid_min"] == pytest.approx(0.02)
    one_sided = dict(bar)
    one_sided["yes_bid"] = {"open_dollars": "0", "close_dollars": "0"}
    one_sided["yes_ask"] = {"open_dollars": "0.01", "close_dollars": "0.01"}
    assert parse_candle(one_sided, close)["two_sided"] is False
    assert parse_candle({**bar, "volume_fp": "0"}, close) is None
    assert parse_candle({**bar, "end_period_ts": close - 2 * 3600}, close) is None


def test_batch_pack_stays_under_the_period_cap():
    # 48h of 1-minute bars is 2,880 periods. Three markets share a window; the fourth does not.
    items = [{"id": i, "s": 0, "e": 48 * 3600} for i in range(4)]
    assert request_periods(3, 0, 48 * 3600, 1) == 3 * 2880
    batches = pack_candle_batches(items, lambda r: r["s"], lambda r: r["e"], period_minutes=1,
                                  max_periods=9000, max_tickers=100)
    assert [len(b[2]) for b in batches] == [3, 1]
    # Hourly bars pack many markets when their closes match.
    hourly = [{"id": i, "s": 0, "e": 72 * 3600} for i in range(120)]
    packed = pack_candle_batches(hourly, lambda r: r["s"], lambda r: r["e"], period_minutes=60,
                                 max_periods=9000, max_tickers=100)
    assert max(len(b[2]) for b in packed) <= 100
    assert sum(len(b[2]) for b in packed) == 120
