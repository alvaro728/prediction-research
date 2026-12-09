"""H12 stage 1 command line.

  python -m h12.stage1 dryrun       --window-end 2026-12-06 --out data/h12/stage1/dryrun   # metadata only, any time
  python -m h12.stage1 universe     --window-end tag --out data/h12/stage1/run              # gated: lock tag + 11 Dec
  python -m h12.stage1 pull-trades  --out data/h12/stage1/run                               # gated
  python -m h12.stage1 simulate     --config h12/stage1_config.json --out ...               # gated, blind: no outcomes
  python -m h12.stage1 unblind      --unblind --config ... --out ...                        # gated, once

`dryrun` is the only step that works before the lock. It reads metadata and never a trade of a Mentions market,
a result or a P&L. All times in reports are America/New_York unless labelled UTC.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from prlib.kalshi import Kalshi

from . import guard, pull, report, simulate, stats, universe
from .config import NY, Stage1Config
from .fees import maker_fee_micro


def git_sha() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except Exception:  # noqa: BLE001
        return "unknown"


INTERVAL = 0.25


def make_client() -> Kalshi:
    # authenticate=False: stage 1 is public data only and never touches a key.
    return Kalshi(authenticate=False, min_interval=INTERVAL)


def _write_universe(out: Path, events: pd.DataFrame, mk: pd.DataFrame, manifest: dict) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    events.to_parquet(out / "universe_events.parquet", index=False)
    mk.to_parquet(out / "universe_markets.parquet", index=False)
    manifest = {**manifest, "summary": universe.summarize(events, mk), "git_sha": git_sha()}
    (out / "universe_manifest.json").write_text(json.dumps(manifest, indent=1, default=str, sort_keys=True))
    return manifest


def estimate_pull(mk: pd.DataFrame, cutoff_us: int, bench: dict) -> dict:
    """Request count and time from market metadata (volume_fp, open_time) plus a measured latency and trade size."""
    u = mk[mk["in_universe"]].copy()
    vol = pd.to_numeric(u["volume_fp"], errors="coerce").fillna(0)
    straddle = (pd.to_datetime(u["open_time"], utc=True, format="ISO8601") < pd.Timestamp(cutoff_us, unit="us", tz="UTC")).sum()
    out = {"markets": int(len(u)), "markets_needing_historical_tier": int(straddle), "total_volume_contracts": float(vol.sum())}
    for label, size in (("mean_size", bench["mean_trade_size"]), ("median_size", bench["median_trade_size"])):
        n = (vol / size).clip(lower=0)
        req = int(np.maximum(1, np.ceil(n / 1000)).sum()) + int(straddle)
        out[label] = {"assumed_contracts_per_trade": size, "trades_upper_bound": int(n.sum()), "requests": req}
    req_floor = int(len(u) + straddle)
    out["requests_floor"] = req_floor
    lat = max(bench["median_request_s"], INTERVAL)   # a worker waits at least the client's request spacing
    out["seconds_per_request_measured"] = bench["median_request_s"]
    out["seconds_per_request_used"] = lat
    out["runtime_minutes"] = {f"{w}_workers": {k: round(v * lat / w / 60, 1) for k, v in
                                               (("floor", req_floor), ("mean_size", out["mean_size"]["requests"]),
                                                ("median_size", out["median_size"]["requests"]))} for w in (1, 2, 3)}
    return out


def benchmark(client: Kalshi, n: int = 5) -> dict:
    """Latency and trade size on the global trade tape (all categories, newest first). Reads no Mentions market."""
    lat, sizes = [], []
    cursor = None
    for _ in range(n):
        t = time.monotonic()
        d = client.get("/markets/trades", limit=1000, cursor=cursor)
        lat.append(time.monotonic() - t)
        sizes += [float(x["count_fp"]) for x in d["trades"]]
        parsed = [simulate.parse_trade(x) for x in d["trades"]]   # parser check on live schema
        cursor = d.get("cursor")
    sizes.sort()
    return {"requests": n, "median_request_s": round(sorted(lat)[len(lat) // 2], 3), "trades_per_page": len(parsed),
            "mean_trade_size": sum(sizes) / len(sizes), "median_trade_size": sizes[len(sizes) // 2]}


def cmd_dryrun(a) -> int:
    window_end = date.fromisoformat(a.window_end)
    c = make_client()
    out = Path(a.out)
    events, mk, manifest = universe.fetch_universe(c, window_end)
    manifest = _write_universe(out, events, mk, manifest)
    cutoff_us = simulate.parse_ts_us(manifest["historical_cutoff"]["trades_created_ts"])
    bench = benchmark(c)
    est = estimate_pull(mk, cutoff_us, bench)
    (out / "dryrun_feasibility.json").write_text(json.dumps({"benchmark": bench, "estimate": est}, indent=1))
    print(json.dumps({"summary": manifest["summary"], "benchmark": bench, "estimate": est}, indent=1, default=str))
    return 0


def _load_universe(out: Path, holdout_only=True) -> pd.DataFrame:
    mk = pd.read_parquet(out / "universe_markets.parquet")
    return mk[mk["in_universe"]].reset_index(drop=True)


def _gate(step: str, now=None, tag_time="auto") -> datetime:
    tt = guard.lock_tag_time() if tag_time == "auto" else tag_time
    return guard.check_gate(step, now, tt)


def cmd_universe(a, now=None, tag_time="auto") -> int:
    lock = _gate("the holdout universe build", now, tag_time)
    window_end = lock.astimezone(NY).date() if a.window_end == "tag" else date.fromisoformat(a.window_end)
    events, mk, manifest = universe.fetch_universe(make_client(), window_end)
    manifest["lock_time"] = lock.isoformat()
    _write_universe(Path(a.out), events, mk, manifest)
    print(json.dumps(universe.summarize(events, mk), indent=1, default=str))
    return 0


def cmd_pull(a, now=None, tag_time="auto") -> int:
    _gate("the holdout trade pull", now, tag_time)
    out = Path(a.out)
    mk = _load_universe(out)
    manifest = json.loads((out / "universe_manifest.json").read_text())
    cutoff_us = simulate.parse_ts_us(manifest["historical_cutoff"]["trades_created_ts"])
    keep = ["ticker", "open_time", "close_time"]
    for col in ("entry_us", "cutoff_us"):
        if col in mk.columns:
            keep.append(col)
    rows = mk[keep].to_dict("records")
    print(pull.pull_all(make_client, rows, cutoff_us, out, workers=a.workers))
    return 0


def cmd_simulate(a, now=None, tag_time="auto") -> int:
    _gate("the holdout simulation", now, tag_time)
    cfg = Stage1Config.load(a.config)
    cfg.require_resolved()
    out = Path(a.out)
    mk = _load_universe(out)
    rows = []
    for r in mk.itertuples():
        trades = pull.read_market(out, r.ticker)
        if trades is None:
            raise SystemExit(f"trades missing for {r.ticker}; run pull-trades first")
        entry, cutoff, sens = getattr(r, "entry_us", None), getattr(r, "cutoff_us", None), getattr(r, "sensitivity_cutoff_us", None)
        if entry is None or cutoff is None or pd.isna(entry) or pd.isna(cutoff):
            f = simulate.simulate_market(r.ticker, trades, None, cfg.block_trades)
        else:
            sens_us = None if sens is None or pd.isna(sens) else int(sens)
            f = simulate.simulate_market(r.ticker, trades, block_trades=cfg.block_trades, entry_us=int(entry),
                                         cutoff_us=int(cutoff), sensitivity_cutoff_us=sens_us)
        rows.append({**f.row(), "event_ticker": r.event_ticker, "series_ticker": r.series_ticker,
                     "fee_type": r.fee_type, "fee_multiplier": r.fee_multiplier})
    fills = pd.DataFrame(rows)
    fills.to_parquet(out / "fills.parquet", index=False)
    man = json.loads((out / "universe_manifest.json").read_text())
    meta = {"universe_hash": man["universe_hash"], "git_sha": git_sha(), "window_end": man["window_end"]}
    (out / "blind_report.md").write_text(report.blind_report(meta, fills))
    print(fills["status"].value_counts().to_string())
    return 0


def fetch_settlements(client, events: list[str]) -> pd.DataFrame:
    """The only place a result is read. Guarded by the caller."""
    rows = []
    for e in events:
        d = client.get(f"/events/{e}", with_nested_markets="true")
        for m in (d.get("markets") or d.get("event", {}).get("markets") or []):
            rows.append({"ticker": m["ticker"], "result": m.get("result"), "settlement_ts": m.get("settlement_ts")})
    return pd.DataFrame(rows)


def _attach_pnl(df: pd.DataFrame, precision: str) -> pd.DataFrame:
    """A5: the deciding precision is cent. Direct-member rounding is computed only to be reported."""
    out = df.copy()
    out["fee_micro"] = [maker_fee_micro(int(q), ft, fm, precision) for q, ft, fm in
                        zip(out["q_micro"], out["fee_type"], out["fee_multiplier"])]
    out["pnl_micro"] = [stats.pnl_micro(int(q), r, int(fe)) for q, r, fe in
                        zip(out["q_micro"], out["result"], out["fee_micro"])]
    return out


def with_tie_shuffle(fills: pd.DataFrame) -> pd.DataFrame:
    """Replace each tied market with its seed-7 shuffle. Untied markets stay on trade_id order.

    When no market has a timestamp tie, the shuffle result is the primary and nothing is flagged.
    An empty assignment into an int64 column is skipped: pandas rejects an empty list there.
    """
    out = fills.copy()
    if "tie_sensitivity_status" not in out.columns:
        return out
    alt = out["tie_sensitivity_status"].notna()
    if not bool(alt.any()):
        return out
    out.loc[alt, "status"] = out.loc[alt, "tie_sensitivity_status"].to_numpy()
    if "tie_sensitivity_q_micro" in out.columns:
        priced = alt & out["tie_sensitivity_q_micro"].notna()
        if bool(priced.any()):
            out.loc[priced, "q_micro"] = out.loc[priced, "tie_sensitivity_q_micro"].to_numpy()
    return out


def settled_event_tickers(mk: pd.DataFrame | None, fills: pd.DataFrame) -> list[str]:
    """Every settled holdout event. An event with no order is still included."""
    if mk is None or "event_ticker" not in getattr(mk, "columns", []):
        return sorted(fills["event_ticker"].dropna().unique())
    mask = pd.Series(True, index=mk.index)
    if "status" in mk.columns:
        mask &= mk["status"].isin(universe.FINAL_STATUSES)
    elif "in_universe" in mk.columns:
        mask &= mk["in_universe"].astype(bool)
    if "window" in mk.columns:
        mask &= mk["window"].eq("holdout_R")
    found = sorted(mk.loc[mask, "event_ticker"].dropna().unique())
    return found or sorted(fills["event_ticker"].dropna().unique())


def analyse(fills: pd.DataFrame, settle: pd.DataFrame, cfg: Stage1Config, mk: pd.DataFrame, meta: dict) -> str:
    """Join settlements to simulated fills and produce the stage 1 report. Pure function, used by tests.

    Anchors already used every settled close, void and scalar included. P&L and the kill sample use only
    yes/no results. The A3 primary interval is filled events. The every-settled-event interval is reported
    beside it and does not decide.
    """
    s = settle.drop_duplicates("ticker").set_index("ticker")["result"]
    f = fills.assign(result=fills["ticker"].map(s))
    placed = f[f["status"].isin(["placed_filled", "placed_unfilled"])]
    bad = placed[~placed["result"].isin(["yes", "no"])]
    good = placed[placed["result"].isin(["yes", "no"])]
    filled = _attach_pnl(good[good["status"] == "placed_filled"], "cent")
    entry = pd.to_datetime(filled["entry_us"], unit="us", utc=True).dt.tz_convert(NY)
    ev_date = pd.to_datetime(filled["event_ticker"].map(lambda t: universe.parse_event_date(t)))
    basis = entry if cfg.week_basis == "entry_date" else ev_date
    filled["week"] = basis.dt.strftime("%G-W%V")
    filled["month"] = entry.dt.strftime("%Y-%m")
    filled["family"] = filled["series_ticker"].map(universe.family)
    n_filled_events = int(filled["event_ticker"].nunique()) if len(filled) else 0
    settled = settled_event_tickers(mk, f)
    head = stats.interval(filled, "event_ticker")
    every = stats.interval(filled, "event_ticker", all_clusters=settled)
    sens = {"series": stats.interval(filled, "series_ticker"), "calendar week": stats.interval(filled, "week"),
            "every settled event": every}
    conc = stats.concentration(filled) if n_filled_events else {"evaluated": False, "fires": False,
                                                                "reason": "no filled contracts", "buckets": []}
    ver = stats.verdict(head, conc, filled_events=n_filled_events)
    shuffled = with_tie_shuffle(f)
    sh_yes = shuffled[shuffled["result"].isin(["yes", "no"])]
    sh_filled = _attach_pnl(sh_yes[sh_yes["status"] == "placed_filled"], "cent")
    tie_iv = stats.interval(sh_filled, "event_ticker")
    direct_rows = _attach_pnl(good[good["status"] == "placed_filled"], "direct")
    direct_iv = stats.interval(direct_rows, "event_ticker")
    cutoff_4h = None
    if "sensitivity_status" in filled.columns:
        cutoff_4h = stats.interval(filled[filled["sensitivity_status"] == "placed_filled"], "event_ticker")
    tickers = mk["event_ticker"].dropna().unique() if mk is not None and "event_ticker" in getattr(mk, "columns", []) else []
    meta = {**meta, "date_code_handling": universe.date_code_rows(tickers),
            "week_basis": cfg.week_basis, "weeks": sorted(filled["week"].dropna().unique()) if len(filled) else [],
            "tie_sensitivity_markets": int(fills["tie_sensitivity_differs"].fillna(False).sum())
            if "tie_sensitivity_differs" in fills.columns else 0}

    def split(col):
        g = filled.groupby(col).agg(contracts=("pnl_micro", "size"), mean_c=("pnl_micro", lambda x: 100 * x.mean() / 1e6),
                                    events=("event_ticker", "nunique")).reset_index()
        return g
    n_orders = len(good)
    n_fills = int((good["status"] == "placed_filled").sum())
    blind = {"F1": n_orders / max(len(f), 1), "F1_orders": n_orders, "F1_universe": len(f),
             "F2": n_fills / n_orders if n_orders else float("nan"), "F2_fills": n_fills, "F2_orders": n_orders,
             "void": int((f["result"] == "void").sum()), "scalar": int((f["result"] == "scalar").sum())}
    dq = {"dropped": int(len(bad)), "dropped_by_result": bad["result"].fillna("missing").value_counts().to_dict(),
          "F4_c": 100 * filled["pnl_micro"].sum() / 1e6 / n_orders if n_orders else float("nan")}
    return report.unblinded_report(meta, head, sens, conc, ver, dq, split("family"), split("month"), blind,
                                   cutoff_4h=cutoff_4h, direct_fee=direct_iv, tie_shuffle=tie_iv)


def cmd_unblind(a, now=None, tag_time="auto") -> int:
    out = Path(a.out)
    tt = guard.lock_tag_time() if tag_time == "auto" else tag_time
    lock = guard.check_unblind(a.unblind, out, now, tt, a.rerun_reason)
    cfg = Stage1Config.load(a.config)
    cfg.require_resolved()
    man = json.loads((out / "universe_manifest.json").read_text())
    mk = pd.read_parquet(out / "universe_markets.parquet")
    if universe.universe_hash(mk) != man["universe_hash"]:
        raise SystemExit("universe file does not match its manifest hash")
    fills = pd.read_parquet(out / "fills.parquet")
    settle = fetch_settlements(make_client(), sorted(mk[mk["in_universe"]]["event_ticker"].unique()))
    settle.to_json(out / "settlements.jsonl", orient="records", lines=True)
    cfg_hash = hashlib.sha256(cfg.to_json().encode()).hexdigest()[:16]
    guard.write_receipt(out, {"opened_utc": datetime.now(timezone.utc).isoformat(), "git_sha": git_sha(),
                              "universe_hash": man["universe_hash"], "config_hash": cfg_hash,
                              "rerun_reason": a.rerun_reason})
    meta = {"git_sha": git_sha(), "config_hash": cfg_hash, "universe_hash": man["universe_hash"],
            "window_end": man["window_end"], "lock_time": lock.isoformat(),
            "observed_historical_cutoff": man.get("historical_cutoff"),
            "holdout_split": man.get("holdout_split") or universe.record_historical_cutoff(man.get("historical_cutoff"))}
    text = analyse(fills, settle, cfg, mk, meta)
    (out / "H12-stage1-result.md").write_text(text)
    print(text)
    return 0


def main(argv=None, now=None, tag_time="auto") -> int:
    ap = argparse.ArgumentParser(prog="python -m h12.stage1", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("dryrun", "universe", "pull-trades", "simulate", "unblind"):
        p = sub.add_parser(name)
        p.add_argument("--out", required=True)
        if name in ("dryrun", "universe"):
            p.add_argument("--window-end", required=True, help="ISO date, inclusive end of holdout R event dates; 'tag' = lock tag date (universe only)")
        if name == "pull-trades":
            p.add_argument("--workers", type=int, default=2)
        if name in ("simulate", "unblind"):
            p.add_argument("--config", default="h12/stage1_config.json")
        if name == "unblind":
            p.add_argument("--unblind", action="store_true", default=False, help="open the settlement join; off by default; refused before 2026-12-11")
            p.add_argument("--rerun-reason", default=None)
    a = ap.parse_args(argv)
    if a.cmd == "dryrun":
        return cmd_dryrun(a)
    fn = {"universe": cmd_universe, "pull-trades": cmd_pull, "simulate": cmd_simulate, "unblind": cmd_unblind}[a.cmd]
    return fn(a, now=now, tag_time=tag_time)


if __name__ == "__main__":
    sys.exit(main())
