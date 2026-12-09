"""Unit tests for the H12 stage 1 pipeline. SYNTHETIC data only: every ticker, price, trade and result below is
invented for the test. No Kalshi market data is read and no result of any real market is used."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from h12 import guard, pull, simulate, stats, universe
from h12.config import UNBLIND_NOT_BEFORE, Stage1Config
from h12.fees import maker_fee_micro
from h12.simulate import Trade, event_anchors, parse_trade, parse_ts_us, simulate_market
from h12.stage1 import analyse, main

NY = ZoneInfo("America/New_York")
CLOSE = parse_ts_us("2026-11-10T20:00:00Z")
H = 3_600_000_000
ENTRY, CUTOFF = CLOSE - 25 * H, CLOSE - 2 * H


def tr(i, ts, yes, taker="yes", block=False):
    return Trade(f"t{i}", ts, int(round(yes * 1e6)), "1.00", taker == "yes", block)


# ------------------------------------------------------------------ simulator
def test_no_trade_before_entry_is_skipped():
    f = simulate_market("M", [tr(1, ENTRY + 1, 0.5)], CLOSE, "include")
    assert f.status == "no_entry_trade"


def test_quote_is_last_trade_at_or_before_entry_and_fill_needs_strictly_higher_yes_price():
    base = [tr(1, ENTRY - 100, 0.40), tr(2, ENTRY, 0.50)]
    f = simulate_market("M", base, CLOSE, "include")
    assert (f.status, f.y0_micro, f.q_micro) == ("placed_unfilled", 500_000, 500_000)
    assert simulate_market("M", base + [tr(3, ENTRY + 5, 0.50)], CLOSE, "include").status == "placed_unfilled"   # at the level
    g = simulate_market("M", base + [tr(3, ENTRY + 5, 0.51)], CLOSE, "include")
    assert (g.status, g.fill_trade_id, g.n_trade_through) == ("placed_filled", "t3", 1)


def test_fill_side_time_and_cutoff():
    base = [tr(1, ENTRY - 1, 0.50)]
    assert simulate_market("M", base + [tr(2, ENTRY + 1, 0.60, taker="no")], CLOSE, "include").status == "placed_unfilled"
    assert simulate_market("M", base + [tr(2, ENTRY, 0.60)], CLOSE, "include").status == "placed_unfilled"        # not after entry
    assert simulate_market("M", base + [tr(2, CUTOFF - 1, 0.60)], CLOSE, "include").status == "placed_filled"
    assert simulate_market("M", base + [tr(2, CUTOFF, 0.60)], CLOSE, "include").status == "placed_unfilled"      # at the cutoff
    assert simulate_market("M", base + [tr(2, CLOSE - H, 0.99)], CLOSE, "include").status == "placed_unfilled"   # during the event window


def test_price_band_edges_are_inclusive():
    for y, status in [(0.09, "out_of_band"), (0.10, "placed_unfilled"), (0.90, "placed_unfilled"), (0.91, "out_of_band")]:
        assert simulate_market("M", [tr(1, ENTRY - 1, y)], CLOSE, "include").status == status


def test_block_trade_policy_changes_the_quote():
    t = [tr(1, ENTRY - 10, 0.30), tr(2, ENTRY - 5, 0.70, block=True)]
    assert simulate_market("M", t, CLOSE, "include").y0_micro == 700_000
    assert simulate_market("M", t, CLOSE, "exclude").y0_micro == 300_000
    with pytest.raises(ValueError):
        simulate_market("M", t, CLOSE, "maybe")


def test_ties_are_counted_and_ordered_by_trade_id():
    t = [tr(1, ENTRY - 5, 0.30), tr(2, ENTRY - 5, 0.35), tr(3, ENTRY, 0.40)]
    f = simulate_market("M", t, CLOSE, "include")
    assert f.entry_trade_id == "t3" and f.ties_at_entry == 0
    f2 = simulate_market("M", t[:2], CLOSE, "include")
    assert f2.entry_trade_id == "t2" and f2.ties_at_entry == 1


def test_missing_close_time():
    assert simulate_market("M", [], None, "include").status == "no_close_time"


def test_parse_trade_uses_outcome_side_only_and_exact_price():
    raw = {"trade_id": "a", "created_time": "2026-11-09T19:00:00.123456Z", "yes_price_dollars": "0.3700",
           "count_fp": "0.28", "taker_side": "no", "taker_outcome_side": "yes", "is_block_trade": False}
    t = parse_trade(raw)
    assert t.taker_yes and t.yes_micro == 370_000 and t.ts_us % 1_000_000 == 123_456
    # A9: taker_side is not a fallback, even when it says yes. Sell-NO is taker_outcome_side yes.
    with pytest.raises(ValueError):
        parse_trade({**raw, "taker_outcome_side": None, "taker_side": "yes"})


def test_buy_yes_and_sell_no_fill_and_zero_size_does_not():
    quote = [tr(1, ENTRY - 1, 0.40)]
    buy_yes = Trade("buy", ENTRY + 5, 600_000, "0.01", True, False)
    sell_no = parse_trade({"trade_id": "sellno", "created_time": "2026-11-09T19:00:01Z", "yes_price_dollars": "0.6000",
                           "count_fp": "2.00", "taker_side": "no", "taker_outcome_side": "yes"})
    assert sell_no.taker_yes
    assert simulate_market("M", quote + [buy_yes], CLOSE, "include").status == "placed_filled"
    assert simulate_market("M", quote + [sell_no], CLOSE, "include").fill_trade_id == "sellno"
    zero = Trade("zero", ENTRY + 5, 600_000, "0", True, False)
    assert simulate_market("M", quote + [zero], CLOSE, "include").status == "placed_unfilled"


def test_event_anchor_is_latest_entry_and_earliest_cutoff_with_4h_sensitivity():
    early, late = CLOSE, CLOSE + 30 * 60 * 1_000_000
    a = event_anchors([early, late])
    assert a["entry_us"] == late - 25 * H
    assert a["cutoff_us"] == early - 2 * H
    assert a["sensitivity_cutoff_us"] == early - 4 * H
    entry, cut, sens = a["entry_us"], a["cutoff_us"], a["sensitivity_cutoff_us"]
    assert entry < sens < cut
    quote = [tr(1, entry, 0.40)]
    between = tr(2, early - 3 * H, 0.60)
    primary = simulate_market("M", quote + [between], block_trades="include", entry_us=entry, cutoff_us=cut,
                              sensitivity_cutoff_us=sens)
    assert primary.status == "placed_filled" and primary.fill_trade_id == "t2"
    assert primary.sensitivity_status == "placed_unfilled"
    both = tr(3, early - 5 * H, 0.55)
    g = simulate_market("M", quote + [both, between], block_trades="include", entry_us=entry, cutoff_us=cut,
                        sensitivity_cutoff_us=sens)
    assert g.fill_trade_id == "t3" and g.sensitivity_fill_trade_id == "t3"
    # A wide gap: entry is after the earliest cutoff, so nothing can fill, but the quote at entry still counts.
    far = event_anchors([early, early + 30 * 24 * H])
    assert far["entry_us"] > far["cutoff_us"]
    wide = simulate_market("M", [tr(1, far["entry_us"], 0.40), tr(2, far["cutoff_us"] - 1, 0.90)],
                           block_trades="include", entry_us=far["entry_us"], cutoff_us=far["cutoff_us"],
                           sensitivity_cutoff_us=far["sensitivity_cutoff_us"])
    assert wide.status == "placed_unfilled" and wide.y0_micro == 400_000 and wide.sensitivity_status == "placed_unfilled"


def test_fill_ties_take_the_earlier_trade_id():
    base = [tr(1, ENTRY - 1, 0.40)]
    later_id = Trade("t9", ENTRY + 10, 600_000, "1", True, False)
    earlier_id = Trade("t2", ENTRY + 10, 700_000, "1", True, False)
    f = simulate_market("M", base + [later_id, earlier_id], CLOSE, "include")
    assert f.fill_trade_id == "t2"


# ------------------------------------------------------------------ fees and P&L
def test_maker_fee_is_zero_for_quadratic_and_scheduled_for_maker_series():
    assert maker_fee_micro(500_000, "quadratic", 1, "cent") == 0
    assert maker_fee_micro(500_000, "quadratic_with_maker_fees", 1, "cent") == 10_000      # 0.0175*0.25 = 0.4375c, rounded up to 1c
    assert maker_fee_micro(500_000, "quadratic_with_maker_fees", 1, "direct") == 4_400     # rounded up to $0.0001
    with pytest.raises(ValueError):
        maker_fee_micro(0, "quadratic", 1, "cent")


def test_pnl_micro():
    assert stats.pnl_micro(400_000, "no", 0) == 600_000
    assert stats.pnl_micro(400_000, "yes", 0) == -400_000
    assert stats.pnl_micro(400_000, "no", 10_000) == 590_000
    with pytest.raises(ValueError):
        stats.pnl_micro(400_000, "", 0)


def test_bucket_edges():
    idx = stats.bucket_index
    assert [idx(x) for x in (0, 99_999, 100_000, 899_999, 900_000, 999_999, 1_000_000)] == [0, 0, 1, 8, 9, 9, 9]


# ------------------------------------------------------------------ bootstrap and concentration
def frame(rows):
    return pd.DataFrame(rows, columns=["event_ticker", "series_ticker", "y0_micro", "pnl_micro"])


def test_bootstrap_is_seeded_and_brackets_the_mean():
    rng = np.random.default_rng(1)
    v, w = rng.normal(0.05, 0.3, 80), rng.integers(1, 6, 80).astype(float)
    a, b = stats.cluster_bootstrap(v, w), stats.cluster_bootstrap(v, w)
    assert a == b
    lo, hi = a[95]
    assert lo < 100 * v.sum() / w.sum() < hi and a[90][0] > lo and a[90][1] < hi


def test_bootstrap_all_positive_has_positive_lower_bound_and_zero_mean_does_not():
    pos = frame([(f"E{i}", "S", 500_000, 100_000 + (i % 3) * 1000) for i in range(40)])
    assert stats.interval(pos, "event_ticker").ci95_c[0] > 0
    zero = frame([(f"E{i}", "S", 500_000, (-1) ** i * 500_000) for i in range(40)])
    iv = stats.interval(zero, "event_ticker")
    assert iv.ci95_c[0] < 0 < iv.ci95_c[1] and iv.mean_c == pytest.approx(0.0)
    assert stats.interval(zero.head(10), "event_ticker").note == "under 30 clusters"


def test_all_events_population_adds_zero_clusters():
    d = frame([(f"E{i}", "S", 500_000, 100_000) for i in range(3)])
    base = stats.interval(d, "event_ticker")
    more = stats.interval(d, "event_ticker", all_clusters=[f"E{i}" for i in range(10)])
    assert base.clusters == 3 and more.clusters == 10 and more.mean_c == base.mean_c
    assert more.ci95_c[0] < base.ci95_c[0] or np.isnan(base.ci95_c[0]) is False


def test_concentration_leave_one_bucket_out_and_event_share():
    # bucket 4 (40-50c) carries all profit; the other buckets lose
    rows = [(f"E{i}", "S", 450_000, 200_000) for i in range(10)] + [(f"F{i}", "S", 650_000, -50_000) for i in range(10)]
    c = stats.concentration(frame(rows))
    assert c["best_bucket"] == "40-50c" and c["bucket_clause_fires"] and not c["event_clause_fires"] and c["fires"]
    # profit spread across buckets, one event over 50%
    rows = [("BIG", "S", 450_000, 900_000)] + [(f"E{i}", "S", 250_000 + 100_000 * (i % 4), 10_000) for i in range(10)]
    c = stats.concentration(frame(rows))
    assert c["event_clause_fires"] and c["top_event"] == "BIG" and c["top_event_share"] > 0.5
    # healthy: many events, several buckets, all positive
    rows = [(f"E{i}", "S", 150_000 + 100_000 * (i % 7), 50_000) for i in range(70)]
    c = stats.concentration(frame(rows))
    assert c["evaluated"] and not c["fires"] and c["loo_mean_c"] > 0


def test_concentration_uses_signed_share_exact_half_and_lower_bucket_on_a_tie():
    # Four +$40 events and one -$60 event. Total +$100. The loss is 60% in absolute value and does not fire.
    rows = [(f"P{i}", "S", 150_000 + 100_000 * i, 40_000_000) for i in range(4)] + [("NEG", "S", 650_000, -60_000_000)]
    c = stats.concentration(frame(rows))
    assert c["evaluated"] and c["top_event_share"] == pytest.approx(0.4) and not c["event_clause_fires"]
    # Exactly 50% does not kill. The two buckets tie, so the lower YES-price bucket is the one removed.
    half = [("A", "S", 250_000, 50_000_000), ("B", "S", 550_000, 50_000_000)]
    c = stats.concentration(frame(half))
    assert c["top_event_share"] == pytest.approx(0.5) and not c["event_clause_fires"]
    assert c["best_bucket"] == "20-30c" and not c["bucket_clause_fires"]


def test_concentration_not_evaluated_when_total_not_positive_and_single_bucket_is_undefined():
    c = stats.concentration(frame([("E1", "S", 450_000, -10_000)]))
    assert not c["evaluated"] and not c["fires"]
    c = stats.concentration(frame([("E1", "S", 450_000, 10_000), ("E2", "S", 460_000, 10_000)]))
    assert c["loo_undefined"] and c["bucket_clause_fires"]


def test_verdict_never_passes_and_uses_the_95_percent_lower_bound():
    rows = [(f"E{i}", "S", 150_000 + 100_000 * (i % 7), 120_000) for i in range(70)]
    d = frame(rows)
    iv, conc = stats.interval(d, "event_ticker"), stats.concentration(d)
    v = stats.verdict(iv, conc)
    assert v["code"] == "NOT_KILLED" and "stage 2" in v["text"]
    noisy = frame([(f"E{i}", "S", 150_000 + 100_000 * (i % 7), [500_000, -400_000][i % 2]) for i in range(70)])
    iv = stats.interval(noisy, "event_ticker")
    assert iv.mean_c > 0 and iv.ci95_c[0] < 0
    assert stats.verdict(iv, stats.concentration(noisy))["text"] == "killed, underpowered below ~5c"
    empty = stats.interval(frame([]).astype({"pnl_micro": int}), "event_ticker")
    insufficient = stats.verdict(empty, {})
    assert insufficient["code"] == "INSUFFICIENT" and insufficient["counts_as_kill"]
    assert insufficient["lower95_c"] is None and "nan" not in insufficient["text"].lower()


# ------------------------------------------------------------------ guard and CLI
def test_gate_needs_date_and_tag():
    before = UNBLIND_NOT_BEFORE - timedelta(seconds=1)
    after = UNBLIND_NOT_BEFORE
    tag = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    with pytest.raises(SystemExit) as e:
        guard.check_gate("x", before, tag)
    assert e.value.code == 2
    with pytest.raises(SystemExit):
        guard.check_gate("x", after, None)
    assert guard.check_gate("x", after, tag) == tag
    with pytest.raises(ValueError):
        guard.check_gate("x", datetime(2026, 12, 12), tag)


def test_unblind_is_off_by_default_and_opens_once(tmp_path):
    tag, after = datetime(2026, 12, 10, tzinfo=timezone.utc), datetime(2026, 12, 11, 9, tzinfo=NY)
    with pytest.raises(SystemExit):
        guard.check_unblind(False, tmp_path, after, tag)
    assert guard.check_unblind(True, tmp_path, after, tag) == tag
    guard.write_receipt(tmp_path, {"git_sha": "x"})
    with pytest.raises(SystemExit):
        guard.check_unblind(True, tmp_path, after, tag)
    assert guard.check_unblind(True, tmp_path, after, tag, rerun_reason="bug in week label") == tag


def test_cli_refuses_without_flag_before_date_and_without_tag(tmp_path):
    out = str(tmp_path)
    tag = datetime(2026, 12, 10, tzinfo=timezone.utc)
    early, late = datetime(2026, 12, 10, 23, 59, tzinfo=NY), datetime(2026, 12, 11, 0, 1, tzinfo=NY)
    for argv in (["unblind", "--out", out],                       # flag off
                 ["unblind", "--out", out, "--unblind"],          # flag on, before the date
                 ["pull-trades", "--out", out],                   # holdout trade pull, before the date
                 ["simulate", "--out", out],
                 ["universe", "--out", out, "--window-end", "tag"]):
        with pytest.raises(SystemExit) as e:
            main(argv, now=early, tag_time=tag)
        assert e.value.code == 2
    with pytest.raises(SystemExit) as e:
        main(["unblind", "--out", out, "--unblind"], now=late, tag_time=None)   # after the date, no lock tag
    assert e.value.code == 2


def test_unresolved_config_refuses(tmp_path):
    cfg = Stage1Config()
    assert set(cfg.unresolved()) == {"block_trades", "bootstrap_population", "week_basis"}
    with pytest.raises(SystemExit):
        cfg.require_resolved()
    with pytest.raises(ValueError):
        Stage1Config(block_trades="sometimes").require_resolved()
    Stage1Config("include", "filled_events", "event_date", None).require_resolved()
    p = tmp_path / "c.json"
    p.write_text('{"bogus": 1}')
    with pytest.raises(ValueError):
        Stage1Config.load(p)


# ------------------------------------------------------------------ universe (metadata only)
def test_event_dates():
    d = universe.parse_event_date
    assert d("KXEARNINGSMENTIONCOST-26DEC10") == date(2026, 12, 10)
    assert d("KXPRESMENTION-DJT26APR30") == date(2026, 4, 30)
    assert d("KXWBCMENTION-26MAR162000VENITA") == date(2026, 3, 16)
    assert d("KXEARNINGSMENTIONAMC-25JUN") is None
    assert d("KXLEAVITTMENTIONDURATION-APR0926") is None
    assert d("KXFOO-26FEB30") is None and d("NODASH") is None
    w = universe.window_of
    end = date(2026, 12, 6)
    assert [w(date(2026, 10, 6), end), w(date(2026, 10, 7), end), w(end, end), w(date(2026, 12, 7), end), w(None, end)] == \
        ["dev", "holdout_R", "holdout_R", "future", "undated"]


RAW_MARKET = {"ticker": "KXTEST-26NOV10-AAA", "event_ticker": "KXTEST-26NOV10", "status": "finalized", "market_type": "binary",
              "open_time": "2026-10-20T15:00:00Z", "close_time": "2026-11-10T20:00:00.244Z", "volume_fp": "100.00",
              "rules_primary": "If X is said ...", "custom_strike": {"Word": "X"}, "yes_sub_title": "X",
              "result": "SYNTHETIC-RESULT", "settlement_value_dollars": "1.0000", "expiration_value": "SYNTHETIC",
              "last_price_dollars": "0.9900", "yes_bid_dollars": "0.9800", "settlement_ts": "2026-11-10T21:00:00Z",
              "occurrence_datetime": "2026-11-10T19:00:00Z", "previous_price_dollars": "0.4"}


def test_sanitize_market_keeps_only_allow_listed_fields():
    s = universe.sanitize_market(RAW_MARKET)
    assert set(s) == set(universe.MARKET_FIELDS)
    banned = ("result", "settlement_value_dollars", "expiration_value", "last_price_dollars", "yes_bid_dollars",
              "settlement_ts", "occurrence_datetime", "previous_price_dollars")
    assert not any(k in s for k in banned)
    assert "SYNTHETIC" not in str(s)


def test_series_fee_screen():
    series = [{"ticker": "A", "fee_type": "quadratic", "fee_multiplier": 1}, {"ticker": "B", "fee_type": "quadratic_with_maker_fees", "fee_multiplier": 1},
              {"ticker": "CDURATION", "fee_type": "quadratic", "fee_multiplier": 1}, {"ticker": "D", "fee_type": "quadratic", "fee_multiplier": 2},
              {"ticker": "E", "fee_type": "quadratic", "fee_multiplier": 1}]
    sc = [{"series_ticker": "E", "fee_type": "quadratic_with_maker_fees", "fee_multiplier": 1}]
    ec = [{"event_ticker": "A-26NOV10", "fee_type_override": "flat", "fee_multiplier_override": None},
          {"event_ticker": "A-26NOV11", "fee_type_override": None, "fee_multiplier_override": None}]
    kept, excluded, overrides = universe.series_fee_screen(series, sc, ec)
    assert list(kept) == ["A"] and set(excluded) == {"B", "CDURATION", "D", "E"} and list(overrides) == ["A-26NOV10"]


class FakeKalshi:
    """Offline stand-in for prlib.kalshi.Kalshi serving invented payloads."""

    def __init__(self, events=None, trades=None, cutoff="2026-10-07T00:00:00Z"):
        self.events, self.trades, self.cutoff, self.calls = events or {}, trades or {}, cutoff, []

    def get(self, path, **p):
        self.calls.append((path, p))
        if path == "/series":
            return {"series": [{"ticker": s, "fee_type": "quadratic", "fee_multiplier": 1} for s in self.events]}
        if path == "/series/fee_changes":
            return {"series_fee_change_arr": []}
        if path == "/events/fee_changes":
            return {"event_fee_changes": [], "cursor": ""}
        if path == "/historical/cutoff":
            return {"trades_created_ts": self.cutoff, "market_settled_ts": self.cutoff}
        if path == "/events":
            return {"events": self.events[p["series_ticker"]], "cursor": ""}
        if path in ("/markets/trades", "/historical/trades"):
            tier = "hist" if path.startswith("/hist") else "live"
            allt = self.trades.get((p["ticker"], tier), [])
            start = int(p["cursor"]) if p.get("cursor") else 0
            page = allt[start:start + p["limit"]]
            nxt = start + p["limit"]
            return {"trades": page, "cursor": str(nxt) if nxt < len(allt) else ""}
        raise AssertionError(path)

    def paginate(self, path, key, **p):
        cursor = None
        while True:
            d = self.get(path, cursor=cursor, **p)
            yield from d.get(key) or []
            cursor = d.get("cursor")
            if not cursor:
                return


def synthetic_events():
    mk = lambda e, w, close: {**RAW_MARKET, "ticker": f"{e}-{w}", "event_ticker": e, "close_time": close}  # noqa: E731
    return {"KXTEST": [
        {"event_ticker": "KXTEST-26NOV10", "series_ticker": "KXTEST", "title": "t", "sub_title": "s", "strike_period": "",
         "mutually_exclusive": False, "markets": [mk("KXTEST-26NOV10", "A", "2026-11-10T20:00:00Z"), mk("KXTEST-26NOV10", "B", "2026-11-10T20:30:00Z")]},
        {"event_ticker": "KXTEST-26SEP03", "series_ticker": "KXTEST", "title": "t", "sub_title": "s", "strike_period": "",
         "mutually_exclusive": False, "markets": []},
        {"event_ticker": "KXTEST-26DEC20", "series_ticker": "KXTEST", "title": "t", "sub_title": "s", "strike_period": "",
         "mutually_exclusive": False, "markets": [mk("KXTEST-26DEC20", "A", "2026-12-20T20:00:00Z")]},
        {"event_ticker": "KXTEST-NODATE", "series_ticker": "KXTEST", "title": "t", "sub_title": "s", "strike_period": "",
         "mutually_exclusive": False, "markets": [mk("KXTEST-NODATE", "A", "2026-11-01T20:00:00Z")]},
    ]}


def test_fetch_universe_counts_and_never_stores_outcomes(tmp_path):
    events, mk, man = universe.fetch_universe(FakeKalshi(synthetic_events()), date(2026, 12, 6), log=lambda *_: None)
    s = universe.summarize(events, mk)
    assert s["universe_events"] == 1 and s["universe_markets"] == 2
    assert s["events_by_window"] == {"dev": 1, "future": 1, "holdout_R": 1, "undated": 1}
    assert s["undated_markets_listed"] == 1 and s["undated_markets_closing_in_holdout_range"] == 1
    assert s["close_lag_vs_event_max"]["max_s"] == 1800.0
    u = mk[mk["in_universe"]]
    assert u["entry_us"].nunique() == 1
    assert int(u["latest_close_us"].iloc[0]) == parse_ts_us("2026-11-10T20:30:00Z")
    assert int(u["entry_us"].iloc[0]) == parse_ts_us("2026-11-10T20:30:00Z") - 25 * H
    assert int(u["cutoff_us"].iloc[0]) == parse_ts_us("2026-11-10T20:00:00Z") - 2 * H
    assert int(u["sensitivity_cutoff_us"].iloc[0]) == parse_ts_us("2026-11-10T20:00:00Z") - 4 * H
    excluded = set(mk.loc[~mk["in_universe"], "exclusion"])
    assert "window_future" in excluded and "window_undated" in excluded
    assert man["universe_hash"] == universe.universe_hash(mk) and len(man["universe_hash"]) == 64
    cols = set(mk.columns) | set(events.columns)
    assert not {"result", "settlement_value_dollars", "settlement_ts", "last_price_dollars", "yes_bid_dollars"} & cols
    assert "SYNTHETIC" not in mk.to_csv()


def test_anchors_ignore_unsettled_close_times():
    settled = {"status": "finalized", "close_time": "2026-11-10T20:00:00Z"}
    later = {"status": "settled", "close_time": "2026-11-10T20:30:00Z"}
    active = {"status": "active", "close_time": "2026-12-20T20:00:00Z"}
    a = universe.anchors_for_markets([settled, later, active])
    assert a["latest_close_us"] == parse_ts_us("2026-11-10T20:30:00Z")
    assert a["earliest_close_us"] == parse_ts_us("2026-11-10T20:00:00Z")
    assert universe.anchors_for_markets([active])["entry_us"] is None


# ------------------------------------------------------------------ puller
def raw_trade(i, iso, yes="0.50", side="yes"):
    return {"trade_id": f"id{i}", "created_time": iso, "yes_price_dollars": yes, "no_price_dollars": f"{1 - float(yes):.4f}",
            "count_fp": "1.00", "taker_side": side, "taker_outcome_side": side, "is_block_trade": False, "ticker": "M"}


def test_estimate_pull_handles_mixed_timestamp_formats():
    from h12.stage1 import estimate_pull
    mk = pd.DataFrame({"in_universe": [True, True], "open_time": ["2026-10-19T23:24:42.244Z", "2026-10-01T00:00:00Z"],
                       "volume_fp": ["5000.00", "10.00"]})
    est = estimate_pull(mk, parse_ts_us("2026-10-07T00:00:00Z"), {"mean_trade_size": 100.0, "median_trade_size": 10.0, "median_request_s": 0.5})
    assert est["markets_needing_historical_tier"] == 1 and est["requests_floor"] == 3 and est["mean_size"]["requests"] == 3


def test_pull_routes_tiers_and_deduplicates(tmp_path):
    cutoff = parse_ts_us("2026-10-07T00:00:00Z")
    hist = [raw_trade(1, "2026-10-06T23:00:00Z"), raw_trade(2, "2026-10-06T23:59:59Z")]
    live = [raw_trade(2, "2026-10-06T23:59:59Z"), raw_trade(3, "2026-10-07T01:00:00Z")]    # id2 appears in both tiers
    c = FakeKalshi(trades={("M", "hist"): hist, ("M", "live"): live})
    got, st = pull.fetch_market_trades(c, "M", "2026-10-06T00:00:00Z", "2026-10-08T12:00:00Z", cutoff)
    assert sorted(t["trade_id"] for t in got) == ["id1", "id2", "id3"] and st["historical"] and st["live"] and st["requests"] == 2
    c2 = FakeKalshi(trades={("M", "live"): live})
    _, st2 = pull.fetch_market_trades(c2, "M", "2026-11-01T00:00:00Z", "2026-11-09T12:00:00Z", cutoff)
    assert st2["historical"] is False and [p for p, _ in c2.calls] == ["/markets/trades"]
    c3 = FakeKalshi()
    pull.fetch_market_trades(c3, "M", "2026-09-01T00:00:00Z", "2026-09-20T12:00:00Z", cutoff)
    assert [p for p, _ in c3.calls] == ["/historical/trades"]


def test_pull_window_stops_two_hours_before_close_and_paginates():
    cutoff = parse_ts_us("2026-10-07T00:00:00Z")
    many = [raw_trade(i, "2026-11-01T00:00:00Z") for i in range(2500)]
    c = FakeKalshi(trades={("M", "live"): many})
    got, st = pull.fetch_market_trades(c, "M", "2026-10-30T00:00:00Z", "2026-11-09T12:00:00Z", cutoff)
    assert len(got) == 2500 and st["pages"] == 3
    max_ts = c.calls[0][1]["max_ts"]
    assert max_ts == parse_ts_us("2026-11-09T10:00:00Z") // 1_000_000 + 1


def test_pull_window_covers_entry_when_event_closes_are_weeks_apart():
    early = parse_ts_us("2026-11-09T12:00:00Z")
    a = event_anchors([early, early + 30 * 24 * H])
    assert a["entry_us"] > a["cutoff_us"]
    tier = parse_ts_us("2026-10-07T00:00:00Z")
    c = FakeKalshi(trades={("M", "live"): []})
    pull.fetch_market_trades(c, "M", "2026-10-30T00:00:00Z", "2026-11-09T12:00:00Z", tier,
                             entry_us=a["entry_us"], fill_cutoff_us=a["cutoff_us"])
    max_ts = c.calls[0][1]["max_ts"]
    per_market_end = (early - 2 * H) // 1_000_000 + 1
    assert max_ts >= a["entry_us"] // 1_000_000 and max_ts > per_market_end


def test_pull_all_resumes_and_roundtrips(tmp_path):
    cutoff = parse_ts_us("2026-10-07T00:00:00Z")
    c = FakeKalshi(trades={("M", "live"): [raw_trade(1, "2026-11-01T00:00:00Z", yes="0.42")]})
    rows = [{"ticker": "M", "open_time": "2026-10-30T00:00:00Z", "close_time": "2026-11-09T12:00:00Z"}]
    t = pull.pull_all(lambda: c, rows, cutoff, tmp_path, workers=1, log=lambda *_: None)
    assert t == {"markets": 1, "trades": 1, "requests": 1}
    assert pull.pull_all(lambda: c, rows, cutoff, tmp_path, workers=1, log=lambda *_: None)["markets"] == 0
    back = pull.read_market(tmp_path, "M")
    assert back[0].yes_micro == 420_000 and pull.read_market(tmp_path, "nope") is None


# ------------------------------------------------------------------ end to end on synthetic fills
def test_analyse_end_to_end_synthetic():
    rng = np.random.default_rng(3)
    rows, settle = [], []
    for e in range(60):
        for m in range(4):
            tk = f"KXSYN-26NOV{(e % 20) + 1:02d}-E{e}-{m}"
            y0 = int(rng.integers(150_000, 850_000))
            filled = bool(rng.random() < 0.6)
            rows.append({"ticker": tk, "status": "placed_filled" if filled else "placed_unfilled", "entry_us": ENTRY + e * H,
                         "y0_micro": y0, "q_micro": 1_000_000 - y0, "event_ticker": f"KXSYN-26NOV{(e % 20) + 1:02d}-E{e}",
                         "series_ticker": "KXSYNMENTION" if e % 2 else "KXEARNINGSMENTIONSYN", "fee_type": "quadratic", "fee_multiplier": 1})
            settle.append({"ticker": tk, "result": "no" if rng.random() < y0 / 1e6 * 0.5 + 0.5 else "yes"})
    settle.append({"ticker": "KXSYN-VOID", "result": "scalar"})
    rows.append({"ticker": "KXSYN-VOID", "status": "placed_filled", "entry_us": ENTRY, "y0_micro": 500_000, "q_micro": 500_000,
                 "event_ticker": "KXSYN-26NOV01-VOID", "series_ticker": "KXSYNMENTION", "fee_type": "quadratic", "fee_multiplier": 1})
    cfg = Stage1Config("include", "filled_events", "event_date", "cent")
    text = analyse(pd.DataFrame(rows), pd.DataFrame(settle), cfg, None, {"git_sha": "synthetic"})
    assert "Registered kill rule, quoted unchanged" in text and "Widest 95% interval" in text
    assert "Dropped after the join" in text and "scalar" in text
    assert "## Verdict: **" in text and "Stage 1 can only kill" in text
    # all_events population and entry-date weeks also run
    analyse(pd.DataFrame(rows), pd.DataFrame(settle), Stage1Config("exclude", "all_events", "entry_date", "direct"), None, {})


def test_cent_fee_decides_and_4h_cutoff_does_not(tmp_path):
    rows, settle = [], []
    for i in range(8):
        tk = f"M{i}"
        rows.append({"ticker": tk, "status": "placed_filled", "sensitivity_status": "placed_unfilled",
                     "entry_us": ENTRY, "y0_micro": 500_000, "q_micro": 500_000,
                     "event_ticker": f"KXSYN-26NOV{i + 1:02d}", "series_ticker": "KXSYNMENTION",
                     "fee_type": "quadratic_with_maker_fees", "fee_multiplier": 1})
        settle.append({"ticker": tk, "result": "no"})
    text = analyse(pd.DataFrame(rows), pd.DataFrame(settle), Stage1Config("include", "filled_events", "event_date", "direct"),
                   None, {"git_sha": "synthetic"})
    assert "| event (headline) | 8 | 8 | +49.00c |" in text
    assert "Direct-member mean +49.56c" in text
    assert "4h cutoff sensitivity" in text and "does not decide" in text
    assert "## Verdict: **KILLED**" in text and "UNDEFINED" not in text.split("## Concentration")[0]


def test_a2_a3_a4_config_and_block_trades_required():
    cfg = Stage1Config.load("h12/stage1_config.json")
    assert (cfg.block_trades, cfg.bootstrap_population, cfg.week_basis) == ("exclude", "filled_events", "event_date")
    cfg.require_resolved()
    with pytest.raises(TypeError):
        simulate_market("M", [], CLOSE)
    blocked = [tr(1, ENTRY - 10, 0.30), tr(2, ENTRY - 5, 0.70, block=True)]
    assert simulate_market("M", blocked, CLOSE, cfg.block_trades).y0_micro == 300_000


def test_anchors_include_void_and_scalar_pnl_keeps_yes_no_only():
    markets = [
        {"status": "finalized", "close_time": "2026-11-10T18:00:00Z", "result": "void"},
        {"status": "settled", "close_time": "2026-11-10T22:00:00Z", "result": "scalar"},
        {"status": "finalized", "close_time": "2026-11-10T20:00:00Z", "result": "yes"},
        {"status": "active", "close_time": "2026-12-20T20:00:00Z", "result": "yes"},
    ]
    a = universe.anchors_for_markets(markets)
    assert a["earliest_close_us"] == parse_ts_us("2026-11-10T18:00:00Z")
    assert a["latest_close_us"] == parse_ts_us("2026-11-10T22:00:00Z")
    rows, settle = [], []
    for i, (tk, result) in enumerate([("Y1", "yes"), ("Y2", "no"), ("VOID", "void"), ("SCALAR", "scalar")]):
        rows.append({"ticker": tk, "status": "placed_filled", "entry_us": ENTRY, "y0_micro": 400_000, "q_micro": 600_000,
                     "event_ticker": f"KXSYN-26NOV{i + 1:02d}", "series_ticker": "KXSYNMENTION",
                     "fee_type": "quadratic", "fee_multiplier": 1})
        settle.append({"ticker": tk, "result": result})
    text = analyse(pd.DataFrame(rows), pd.DataFrame(settle), Stage1Config("exclude", "filled_events", "event_date", None),
                   None, {})
    assert "| event (headline) | 2 | 2 |" in text
    assert "void" in text and "scalar" in text


def test_every_settled_event_counts_a_missing_order_as_zero_and_one_fill_is_insufficient():
    rows = [{"ticker": "A", "status": "placed_filled", "entry_us": ENTRY, "y0_micro": 400_000, "q_micro": 600_000,
             "event_ticker": "KXSYN-26NOV10", "series_ticker": "KXSYNMENTION", "fee_type": "quadratic", "fee_multiplier": 1}]
    mk = pd.DataFrame({"event_ticker": ["KXSYN-26NOV10", "KXSYN-26NOV11"], "status": ["finalized", "finalized"],
                       "window": ["holdout_R", "holdout_R"], "ticker": ["A", "B"]})
    text = analyse(pd.DataFrame(rows), pd.DataFrame([{"ticker": "A", "result": "no"}]),
                   Stage1Config("exclude", "filled_events", "event_date", None), mk, {})
    assert "| event (headline) | 1 | 1 |" in text
    assert "| every settled event | 2 | 1 |" in text
    assert "INSUFFICIENT" in text and "counts as a kill" in text and "zero P&L" in text
    one = stats.verdict(stats.interval(frame([("E1", "S", 500_000, 100_000)]), "event_ticker"), {})
    assert one["code"] == "INSUFFICIENT" and one["lower95_c"] is None


def test_embedded_dates_are_listed_and_cutoff_stays_7_october():
    assert universe.parse_event_date("KXFOO-26OCT15B") == date(2026, 10, 15)
    assert universe.parse_event_date("KXFOO-DJT26MAR17") == date(2026, 3, 17)
    assert universe.parse_event_date("KXFOO-26OCT1526NOV01") is None
    handled = {r["ticker"]: r["handled"] for r in universe.date_code_rows(
        ["KXFOO-26OCT15B", "KXFOO-DJT26MAR17", "KXFOO-26OCT1526NOV01", "KXFOO-26DEC10"])}
    assert handled == {"KXFOO-26OCT15B": "parsed", "KXFOO-DJT26MAR17": "parsed", "KXFOO-26OCT1526NOV01": "excluded"}
    rec = universe.record_historical_cutoff({"trades_created_ts": "2026-09-01T00:00:00Z"})
    assert rec["fixed_holdout_start"] == "2026-10-07" and rec["split_changed"] is False
    end = date(2026, 12, 6)
    assert universe.window_of(date(2026, 10, 6), end) == "dev" and universe.window_of(date(2026, 10, 7), end) == "holdout_R"
    rows = []
    for i, ticker in enumerate(["KXFOO-26OCT15B", "KXFOO-26NOV10"]):
        rows.append({"ticker": f"M{i}", "status": "placed_filled", "entry_us": ENTRY, "y0_micro": 400_000, "q_micro": 600_000,
                     "event_ticker": ticker, "series_ticker": "KXFOO", "fee_type": "quadratic", "fee_multiplier": 1})
    mk = pd.DataFrame({"event_ticker": ["KXFOO-26OCT15B", "KXFOO-26NOV10"], "status": ["finalized", "finalized"],
                       "window": ["holdout_R", "holdout_R"]})
    text = analyse(pd.DataFrame(rows), pd.DataFrame([{"ticker": "M0", "result": "no"}, {"ticker": "M1", "result": "yes"}]),
                   Stage1Config("exclude", "filled_events", "event_date", None), mk,
                   {"observed_historical_cutoff": {"trades_created_ts": "2026-09-01T00:00:00Z"}})
    assert "`KXFOO-26OCT15B`: parsed" in text and "`KXFOO-26OCT1526NOV01`" not in text
    assert "2026-10-07" in text and "2026-09-01" in text and "was not changed" in text


def test_a4_week_uses_the_event_date():
    entry = parse_ts_us("2027-01-15T15:00:00Z")
    rows = [{"ticker": t, "status": "placed_filled", "entry_us": entry, "y0_micro": 400_000, "q_micro": 600_000,
             "event_ticker": ev, "series_ticker": "S", "fee_type": "quadratic", "fee_multiplier": 1}
            for t, ev in (("A", "KXSYN-26NOV10"), ("B", "KXSYN-26NOV11"))]
    text = analyse(pd.DataFrame(rows), pd.DataFrame([{"ticker": "A", "result": "no"}, {"ticker": "B", "result": "no"}]),
                   Stage1Config("exclude", "filled_events", "event_date", None), None, {})
    event_week = pd.Timestamp(date(2026, 11, 10)).strftime("%G-W%V")
    entry_week = pd.Timestamp("2027-01-15T15:00:00Z").tz_convert(NY).strftime("%G-W%V")
    assert event_week in text and entry_week not in text and "event_date" in text


def test_tie_sensitivity_is_reported_and_does_not_replace_trade_id_order():
    trades = [Trade("t1", ENTRY - 5, 300_000, "1", True, False), Trade("t2", ENTRY - 5, 500_000, "1", True, False),
              Trade("t3", ENTRY - 5, 800_000, "1", True, False)]
    f = simulate_market("M", trades, CLOSE, "exclude")
    assert f.entry_trade_id == "t3" and f.y0_micro == 800_000
    assert f.tie_sensitivity_entry_trade_id == "t2" and f.q_micro != f.tie_sensitivity_q_micro
    assert f.status == f.tie_sensitivity_status == "placed_unfilled"
    assert f.tie_sensitivity_differs is False


def test_untied_markets_keep_the_primary_and_flag_nothing():
    rows, settle = [], []
    for i, ev in enumerate(("KXSYN-26NOV10", "KXSYN-26NOV11")):
        fill = simulate_market(f"M{i}", [tr(1, ENTRY - 10, 0.40), tr(2, ENTRY + 10, 0.60)], CLOSE, "exclude")
        assert fill.tie_sensitivity_differs is False and fill.tie_sensitivity_status is None
        rows.append({**fill.row(), "ticker": f"M{i}", "event_ticker": ev, "series_ticker": "S",
                     "fee_type": "quadratic", "fee_multiplier": 1})
        settle.append({"ticker": f"M{i}", "result": "no"})
    text = analyse(pd.DataFrame(rows), pd.DataFrame(settle), Stage1Config("exclude", "filled_events", "event_date", None),
                   None, {})
    assert "Markets flagged: 0" in text
    assert "| event (headline) | 2 | 2 | +40.00c |" in text
    assert "Seed-7 shuffle theta +40.00c" in text


def test_quote_change_on_an_unfilled_order_does_not_differ():
    trades = [Trade("t1", ENTRY - 5, 300_000, "1", True, False), Trade("t2", ENTRY - 5, 500_000, "1", True, False),
              Trade("t3", ENTRY - 5, 800_000, "1", True, False)]
    f = simulate_market("M", trades, CLOSE, "exclude")
    assert f.status == f.tie_sensitivity_status == "placed_unfilled"
    assert f.q_micro != f.tie_sensitivity_q_micro
    assert f.tie_sensitivity_differs is False


def test_shuffle_flags_when_placement_changes():
    trades = [Trade("t1", ENTRY - 5, 50_000, "1", True, False), Trade("t2", ENTRY - 5, 50_000, "1", True, False),
              Trade("t3", ENTRY - 5, 500_000, "1", True, False)]
    f = simulate_market("M", trades, CLOSE, "exclude")
    assert f.status == "placed_unfilled" and f.tie_sensitivity_status == "out_of_band"
    assert f.tie_sensitivity_differs is True


def test_shuffle_starts_from_ascending_trade_id():
    by_id = {tid: Trade(tid, ENTRY - 5, price, "1", True, False)
             for tid, price in (("t1", 300_000), ("t2", 500_000), ("t3", 800_000))}
    api_order = simulate_market("M", [by_id[i] for i in ("t3", "t1", "t2")], CLOSE, "exclude")
    id_order = simulate_market("M", [by_id[i] for i in ("t1", "t2", "t3")], CLOSE, "exclude")
    assert api_order.entry_trade_id == id_order.entry_trade_id == "t3"
    assert api_order.tie_sensitivity_entry_trade_id == id_order.tie_sensitivity_entry_trade_id == "t2"


def test_tie_flag_ignores_a_different_trade_id_at_the_same_fill_price():
    trades = [Trade(f"t{i}", ENTRY - 5, 500_000, "1", True, False) for i in (1, 2, 3)]
    f = simulate_market("M", trades, CLOSE, "exclude")
    assert f.entry_trade_id == "t3" and f.tie_sensitivity_entry_trade_id == "t2"
    assert f.q_micro == f.tie_sensitivity_q_micro == 500_000
    assert f.status == f.tie_sensitivity_status == "placed_unfilled"
    assert f.tie_sensitivity_differs is False


def test_tie_shuffle_theta_is_reported_and_does_not_decide():
    rows, settle = [], []
    for i, q in enumerate((200_000, 200_000, 400_000, 400_000)):
        rows.append({"ticker": f"M{i}", "status": "placed_filled", "q_micro": q, "y0_micro": 1_000_000 - q,
                     "entry_us": ENTRY, "event_ticker": f"KXSYN-26NOV{i + 10:02d}", "series_ticker": "S",
                     "fee_type": "quadratic", "fee_multiplier": 1,
                     "tie_sensitivity_differs": True, "tie_sensitivity_status": "placed_filled",
                     "tie_sensitivity_q_micro": 800_000})
        settle.append({"ticker": f"M{i}", "result": "no"})
    text = analyse(pd.DataFrame(rows), pd.DataFrame(settle), Stage1Config("exclude", "filled_events", "event_date", None),
                   None, {})
    assert "| event (headline) | 4 | 4 | +70.00c |" in text
    assert "Seed-7 shuffle theta +20.00c" in text and "does not decide the kill" in text
    assert "## Verdict: **NOT_KILLED**" in text


def test_void_and_scalar_are_out_of_orders_fills_and_f2():
    specs = [("Y1", "yes", "placed_filled"), ("Y2", "no", "placed_filled"), ("N1", "no", "placed_unfilled"),
             ("V", "void", "placed_filled"), ("S", "scalar", "placed_filled")]
    rows, settle = [], []
    for i, (tk, result, status) in enumerate(specs):
        rows.append({"ticker": tk, "status": status, "entry_us": ENTRY, "y0_micro": 400_000, "q_micro": 600_000,
                     "event_ticker": f"KXSYN-26NOV{i + 10:02d}", "series_ticker": "S",
                     "fee_type": "quadratic", "fee_multiplier": 1})
        settle.append({"ticker": tk, "result": result})
    text = analyse(pd.DataFrame(rows), pd.DataFrame(settle), Stage1Config("exclude", "filled_events", "event_date", None),
                   None, {})
    assert "F1 (yes/no orders / every settled market, A11): 3/5 = 0.600" in text
    assert "F2 (yes/no fills / yes/no orders): 2/3 = 0.667" in text
    assert "Void markets: 1. Scalar markets: 1." in text
    assert "| event (headline) | 2 | 2 |" in text


def test_digit_beside_yymondd_stays_one_code():
    ticker = "KXWBCMENTION-26MAR162000VENITA"
    assert universe.parse_event_date(ticker) == date(2026, 3, 16)
    note = universe.describe_date_code(ticker)
    assert note["handled"] == "parsed" and note["event_date"] == "2026-03-16" and note["span"] == "26MAR16"
