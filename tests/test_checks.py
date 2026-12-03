from scanner.checks import check_event


def m(t, yb, ya, bs=100, as_=100, st=None, lo=None, hi=None, cs=None, close="2027-01-01T00:00:00Z"):
    return {"ticker": t, "status": "active", "yes_bid_dollars": str(yb), "yes_ask_dollars": str(ya),
            "yes_bid_size_fp": str(bs), "yes_ask_size_fp": str(as_), "strike_type": st,
            "floor_strike": lo, "cap_strike": hi, "custom_strike": cs, "close_time": close}


def test_all_no_arb_flagged():
    ev = {"event_ticker": "E", "mutually_exclusive": True,
          "markets": [m("A", 0.60, 0.62), m("B", 0.50, 0.52)]}
    kinds = {f.kind for f in check_event(ev)}
    assert "H4A_all_no" in kinds


def test_nested_violation_flagged_only_within_underlying():
    team_a, team_b = {"team": "a"}, {"team": "b"}
    ev = {"event_ticker": "E", "mutually_exclusive": False, "markets": [
        m("A10", 0.30, 0.32, st="greater", lo=10, cs=team_a),
        m("A20", 0.40, 0.42, st="greater", lo=20, cs=team_a),   # P(>20) bid above P(>10) ask: violation
        m("B5", 0.10, 0.12, st="greater", lo=5, cs=team_b),     # different team: never compared
    ]}
    fl = [f for f in check_event(ev) if f.kind == "H5_nested"]
    assert len(fl) == 1 and {l["ticker"] for l in fl[0].legs} == {"A10", "A20"}


def test_range_buckets_are_not_thresholds():
    ev = {"event_ticker": "E", "mutually_exclusive": False, "markets": [
        m("X4", 0.48, 0.51, st="less", lo=4, hi=4), m("X7", 0.0, 0.01, st="less", lo=7, hi=7)]}
    assert not [f for f in check_event(ev) if f.kind == "H5_nested"]
