#!/usr/bin/env python3
"""Regression test for the H18 chain-continuity fix (PRD-12). No network.

Rebuilds the 2026-12-09 17:24 ET inputs from data/h18/fed_log.csv (zq prices and
quote times per meeting; anchor contracts are recovered from the logged
e_post = 100 - price), EFFR 3.89 effective 2026-12-08, target 3.75-4.00, meetings
from 2027-01-27 on, and ZQZ26 = 95.930 from the 2026-12-08 run. Then:
  * old behaviour (Dec 9 not in chain)   -> January s_pre == 3.89 (the artifact)
  * fixed chain (Dec 9 carried)          -> January s_pre within 0.03 of 4.14
  * January mapped probabilities sum to 1
  * the Dec 8 inputs reproduce Dec 8's logged values (s_pre, e_post, probs)
  * carried_meetings() rule (> / == / < EFFR effective date) and contract_seed()

The committed data/h18/fed_log.csv only has the 2026-12-06 runs. Tests that
rebuild those Dec 8 / Dec 9 rows skip when the runs are absent. The carry-rule
boundaries and the contract-seed / unseeded fallback still run; the fallback
uses the published incident inputs (EFFR 3.89, ZQZ26 = 95.930) in memory.

Run: venv/bin/python h18/test_chain_regression.py   (also pytest-compatible)
"""
from __future__ import annotations

import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "h18"))
import log_fed as L  # noqa: E402

CSV = ROOT / "data" / "h18" / "fed_log.csv"
RUN8 = "2026-12-08T17:33:06.011460-05:00"
RUN9 = "2026-12-09T17:24:39.066028-05:00"
JAN, DEC9 = date(2027, 1, 27), date(2026, 12, 9)


def _missing_logged_runs() -> list[str]:
    """run_ts_et values this file reconstructs that are not in fed_log.csv."""
    needed = [RUN8, RUN9]
    if not CSV.is_file():
        return needed
    try:
        df = pd.read_csv(CSV, usecols=["run_ts_et"])
    except (OSError, ValueError, pd.errors.ParserError, pd.errors.EmptyDataError):
        return needed
    have = set(df["run_ts_et"].astype(str))
    return [run for run in needed if run not in have]


def _require_logged_runs() -> None:
    missing = _missing_logged_runs()
    if missing:
        pytest.skip(
            "data/h18/fed_log.csv has no rows for "
            + ", ".join(missing)
            + "; committed log does not include the 2026-12-08 and 2026-12-09 "
            "runs, so this historical comparison is skipped"
        )


def _curve_from_run(df: pd.DataFrame, run: str) -> tuple[dict, list[date]]:
    g = df[df.run_ts_et == run].drop_duplicates("meeting_date").sort_values("meeting_date")
    assert len(g) > 0, f"run {run} not in fed_log.csv"
    curve, meetings = {}, []
    for _, r in g.iterrows():
        meetings.append(date.fromisoformat(r.meeting_date))
        sym = r.zq_contract
        curve[sym] = {
            "symbol": sym, "price": float(r.zq_price), "implied_avg_rate": 100.0 - float(r.zq_price),
            "quote_ts_utc": datetime.fromisoformat(r.zq_quote_ts_utc), "last_close": None,
        }
        if str(r.fedwatch_e_source).startswith("anchor:"):
            asym = r.fedwatch_e_source.split(":", 1)[1]
            ap = round(100.0 - float(r.fedwatch_e_post), 6)  # anchor price recovered from logged E
            curve[asym] = {"symbol": asym, "price": ap, "implied_avg_rate": 100.0 - ap,
                           "quote_ts_utc": None, "last_close": None}
    return curve, meetings


def _inputs(df, run):
    r0 = df[df.run_ts_et == run].iloc[0]
    return float(r0.effr), float(r0.current_target_low), float(r0.current_target_high)


def test_dec8_reproduces_logged():
    _require_logged_runs()
    df = pd.read_csv(CSV)
    curve, meetings = _curve_from_run(df, RUN8)
    effr, lo, hi = _inputs(df, RUN8)
    assert meetings[0] == DEC9 and (effr, lo, hi) == (3.89, 3.75, 4.0)
    res = L.compute_fedwatch(meetings, curve, effr, lo, hi)
    g = df[df.run_ts_et == RUN8]
    n = 0
    for _, r in g.iterrows():
        fw = res[date.fromisoformat(r.meeting_date)]
        assert abs(fw["s_pre"] - r.fedwatch_s_pre) < 1e-9, (r.meeting_date, "s_pre")
        assert abs(fw["e_post"] - r.fedwatch_e_post) < 1e-9, (r.meeting_date, "e_post")
        p = L.mapped_prob_for_outcome(fw, {"outcome": r.outcome})
        assert p is not None and abs(p - r.fedwatch_prob) < 1e-9, (r.meeting_date, r.outcome)
        n += 1
    assert n == 50
    # chain wrapper on Dec 8 (EFFR effective 12-07, Dec 9 is open): nothing carried, seed = effr
    res2, seed, chain = L.compute_chain(meetings, [], curve, effr, lo, hi)
    assert seed == "effr" and chain == meetings and res2[meetings[0]]["s_pre"] == effr


def _dec9_inputs():
    df = pd.read_csv(CSV)
    curve9, meetings9 = _curve_from_run(df, RUN9)
    curve8, _ = _curve_from_run(df, RUN8)
    assert meetings9[0] == JAN and DEC9 not in meetings9
    curve = dict(curve9)
    curve["ZQZ26.CBT"] = dict(curve8["ZQZ26.CBT"])  # 95.930 from the Dec 8 run
    assert curve["ZQZ26.CBT"]["price"] == 95.930
    effr, lo, hi = _inputs(df, RUN9)
    assert (effr, lo, hi) == (3.89, 3.75, 4.0)
    assert df[df.run_ts_et == RUN9].effr_effective_date.iloc[0] == "2026-12-08"
    return df, curve, meetings9, effr, lo, hi


def _fallback_curve_inputs():
    """Curve for the contract-seed fallback.

    Uses the logged 2026-12-09 rows when they are in fed_log.csv. The committed
    file does not have them, so the fallback then uses the published incident
    inputs in memory (nothing is written under data/): EFFR 3.89, target
    3.75-4.00, ZQZ26 = 95.930, next open meeting 2027-01-27.
    """
    if not _missing_logged_runs():
        return _dec9_inputs()
    price = 95.930
    curve = {
        "ZQZ26.CBT": {
            "symbol": "ZQZ26.CBT",
            "price": price,
            "implied_avg_rate": 100.0 - price,
            "quote_ts_utc": None,
            "last_close": None,
        }
    }
    return None, curve, [JAN], 3.89, 3.75, 4.0


def test_dec9_old_behaviour_is_the_artifact():
    _require_logged_runs()
    df, curve, meetings, effr, lo, hi = _dec9_inputs()
    old = L.compute_fedwatch(meetings, curve, effr, lo, hi)
    assert abs(old[JAN]["s_pre"] - 3.89) < 1e-12
    logged = df[(df.run_ts_et == RUN9) & (df.meeting_date == JAN.isoformat())].fedwatch_s_pre.iloc[0]
    assert abs(logged - 3.89) < 1e-9  # matches what was actually logged


def test_dec9_fixed_chain():
    _require_logged_runs()
    df, curve, meetings, effr, lo, hi = _dec9_inputs()
    carried, src = L.carried_meetings(meetings, {}, date(2026, 12, 8), date(2026, 12, 9))
    assert carried == [DEC9], carried  # via the calendar only (no network)
    res, seed, chain = L.compute_chain(meetings, carried, curve, effr, lo, hi)
    assert seed == "carried_meeting:2026-12-09", seed
    assert chain == [DEC9] + meetings
    s_pre = res[JAN]["s_pre"]
    assert abs(s_pre - 4.14) < 0.03, s_pre
    assert abs(s_pre - 3.89) > 0.2
    mapped = res[JAN]["mapped"]
    assert abs(sum(mapped.values()) - 1.0) < 1e-9, mapped
    assert all(v >= 0 for v in mapped.values())
    # later meetings keep their logged values (anchored, independent of January's s_pre)
    g = df[df.run_ts_et == RUN9]
    for _, r in g[g.meeting_date != JAN.isoformat()].iterrows():
        fw = res[date.fromisoformat(r.meeting_date)]
        p = L.mapped_prob_for_outcome(fw, {"outcome": r.outcome})
        assert abs(p - r.fedwatch_prob) < 1e-9, (r.meeting_date, r.outcome)
    # the carried meeting must not leak into logged rows: only open meetings are logged
    assert DEC9 not in set(meetings)


def test_carry_rule_boundaries():
    meetings = [JAN]
    today = date(2026, 12, 12)
    # EFFR effective before the meeting -> carried
    assert L.carried_meetings(meetings, {}, date(2026, 12, 8), today)[0] == [DEC9]
    # equal -> carried (EFFR for D is pre-decision)
    assert L.carried_meetings(meetings, {}, DEC9, today)[0] == [DEC9]
    # EFFR effective after the meeting -> dropped (post-decision)
    assert L.carried_meetings(meetings, {}, date(2026, 12, 10), today)[0] == []
    # meeting day itself, Kalshi event passed in from the settled list
    assert L.carried_meetings(meetings, {DEC9: "KXFEDDECISION-26DEC"}, DEC9, DEC9)[1] == {DEC9: "kalshi:KXFEDDECISION-26DEC"}
    # a meeting that is still open is never "carried"
    assert L.carried_meetings([DEC9, JAN], {}, date(2026, 12, 8), DEC9)[0] == []
    # future calendar dates are ignored
    assert L.carried_meetings(meetings, {}, date(2026, 12, 8), date(2026, 12, 8))[0] == []


def test_contract_seed_fallback_matches_carried():
    df, curve, meetings, effr, lo, hi = _fallback_curve_inputs()
    carried_res = L.compute_fedwatch([DEC9] + meetings, curve, effr, lo, hi)
    seed = L.contract_seed(DEC9, JAN, curve, effr)
    assert seed is not None and seed[1] == "ZQZ26.CBT"
    assert abs(seed[0] - carried_res[DEC9]["e_post"]) < 1e-9
    # force the fallback: carried meeting unusable (no ZQZ26 quote) -> chain falls to contract seed or unseeded
    c2 = {k: v for k, v in curve.items() if k != "ZQZ26.CBT"}
    res, method, chain = L.compute_chain(meetings, [DEC9], c2, effr, lo, hi)
    assert method == "unseeded" and res == {}
    # absurd carried quote -> carried fails, contract seed fails the 1pp sanity check -> unseeded
    c3 = dict(curve)
    c3["ZQZ26.CBT"] = dict(curve["ZQZ26.CBT"], price=90.0, implied_avg_rate=10.0)
    res3, method3, chain3 = L.compute_chain(meetings, [DEC9], c3, effr, lo, hi)
    assert method3 == "unseeded" and res3 == {}, method3
    # late-month meeting (M=2 < 7, no anchor): carried meeting can't be inverted -> contract seed (month-average)
    late = date(2026, 12, 29)
    res5, method5, chain5 = L.compute_chain(meetings, [late], curve, effr, lo, hi)
    assert method5 == "contract_seed:ZQZ26.CBT" and chain5 == meetings, method5
    assert abs(res5[JAN]["s_pre"] - (100 - 95.930)) < 1e-9
    # with seed passed explicitly, January s_pre equals that seed
    res4 = L.compute_fedwatch(meetings, curve, effr, lo, hi, seed=4.1436)
    assert res4[JAN]["s_pre"] == 4.1436


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    passed = skipped = 0
    for t in tests:
        try:
            t()
        except pytest.skip.Exception as exc:
            skipped += 1
            print("SKIP", t.__name__, exc)
            continue
        print("PASS", t.__name__)
        passed += 1
    print(f"{passed}/{len(tests)} passed" + (f", {skipped} skipped" if skipped else ""))
