"""Kalshi market scanner (workstream 7; feeds H4 and H5).

  python -m scanner.scan snapshot           # one pass: daily snapshot file + flags
  python -m scanner.scan watch --every 300  # repeat; re-check flags fast to time how long they last

One pass pulls every open event with its markets (combo/multivariate events
excluded), writes a snapshot of price, spread, size, volume, open interest,
expiry and rules for every market, and runs the logic checks in checks.py.

Outputs (large files stay out of git; data/ is ignored except samples):
  data/snapshots/YYYY-MM-DD/markets_HHMMSS.csv.gz
  data/flags/YYYY-MM-DD.jsonl       one line per flag observation

In watch mode each flagged event is re-fetched every --recheck seconds for up
to --follow seconds, so the log shows first_seen, last_seen and duration,
which is what the H4/H5 kill rule needs (five a week, $50+ depth, 10+ seconds).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import json
import signal
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prlib.fees import series_multipliers  # noqa: E402
from prlib.kalshi import Kalshi, KalshiError, f  # noqa: E402
from scanner.checks import check_event  # noqa: E402

SNAP_FIELDS = [
    "snap_ts", "series_ticker", "category", "event_ticker", "mutually_exclusive", "ticker", "title", "yes_sub_title",
    "status", "yes_bid", "yes_ask", "spread", "yes_bid_size", "yes_ask_size", "last_price", "volume_24h", "volume",
    "open_interest", "open_time", "close_time", "expected_expiration_time", "strike_type", "floor_strike",
    "cap_strike", "price_level_structure", "rules_primary",
]


def is_combo(ev: dict) -> bool:
    return str(ev.get("event_ticker", "")).startswith("KXMVE") or str(ev.get("series_ticker", "")).startswith("KXMVE")


def pull_events(k: Kalshi) -> list[dict]:
    evs = [e for e in k.events(status="open", with_nested_markets="true") if not is_combo(e)]
    return evs


def snapshot_rows(evs: list[dict], ts: str) -> list[dict]:
    rows = []
    for e in evs:
        for m in e.get("markets") or []:
            yb, ya = f(m.get("yes_bid_dollars")), f(m.get("yes_ask_dollars"))
            rows.append({
                "snap_ts": ts, "series_ticker": e.get("series_ticker"), "category": e.get("category"),
                "event_ticker": e.get("event_ticker"), "mutually_exclusive": e.get("mutually_exclusive"),
                "ticker": m.get("ticker"), "title": m.get("title") or e.get("title"),
                "yes_sub_title": m.get("yes_sub_title"), "status": m.get("status"),
                "yes_bid": yb, "yes_ask": ya, "spread": round(ya - yb, 4) if ya and yb else None,
                "yes_bid_size": f(m.get("yes_bid_size_fp")), "yes_ask_size": f(m.get("yes_ask_size_fp")),
                "last_price": f(m.get("last_price_dollars")), "volume_24h": f(m.get("volume_24h_fp")),
                "volume": f(m.get("volume_fp")), "open_interest": f(m.get("open_interest_fp")),
                "open_time": m.get("open_time"), "close_time": m.get("close_time"),
                "expected_expiration_time": m.get("expected_expiration_time"),
                "strike_type": m.get("strike_type"), "floor_strike": m.get("floor_strike"),
                "cap_strike": m.get("cap_strike"), "price_level_structure": m.get("price_level_structure"),
                "rules_primary": m.get("rules_primary"),
            })
    return rows


def write_snapshot(rows: list[dict], out: Path, now: dt.datetime) -> Path:
    d = out / "snapshots" / now.strftime("%Y-%m-%d")
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"markets_{now.strftime('%H%M%S')}.csv.gz"
    with gzip.open(p, "wt", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=SNAP_FIELDS)
        w.writeheader()
        w.writerows(rows)
    return p


class FeeCache:
    def __init__(self, k: Kalshi) -> None:
        self.k, self.cache = k, {}

    def taker_mult(self, series_ticker: str) -> float:
        if series_ticker not in self.cache:
            try:
                self.cache[series_ticker] = series_multipliers(self.k.series(series_ticker))[0]
            except KalshiError:
                self.cache[series_ticker] = 1.0
        return self.cache[series_ticker]


def run_checks(evs: list[dict], fees: FeeCache, min_edge: float, min_dollars: float) -> list:
    out = []
    for e in evs:
        flags = check_event(e, 1.0, min_edge)  # cheap first pass at the default multiplier
        if not flags:
            continue
        mult = fees.taker_mult(e.get("series_ticker", ""))
        if mult != 1.0:
            flags = check_event(e, mult, min_edge)
        out += [fl for fl in flags if fl.dollars >= min_dollars]
    return out


def log_flags(flags, out: Path, now: dt.datetime, extra: dict | None = None) -> None:
    if not flags:
        return
    p = out / "flags"
    p.mkdir(parents=True, exist_ok=True)
    with open(p / f"{now.strftime('%Y-%m-%d')}.jsonl", "a") as fh:
        for fl in flags:
            rec = {"ts": now.isoformat(), "kind": fl.kind, "event_ticker": fl.event_ticker, "title": fl.title,
                   "edge_per_set": round(fl.edge_per_set, 5), "max_sets": fl.max_sets,
                   "dollars": round(fl.dollars, 2), "legs": fl.legs, "note": fl.note, **(extra or {})}
            fh.write(json.dumps(rec) + "\n")


def one_pass(k: Kalshi, args, fees: FeeCache) -> list:
    t0 = time.time()
    now = dt.datetime.now(dt.timezone.utc)
    evs = pull_events(k)
    rows = snapshot_rows(evs, now.isoformat())
    path = write_snapshot(rows, Path(args.out), now) if not args.no_snapshot else None
    flags = run_checks(evs, fees, args.min_edge, args.min_dollars)
    log_flags(flags, Path(args.out), now, {"phase": "scan"})
    hard = [fl for fl in flags if fl.kind != "H4B_all_yes"]
    soft = [fl for fl in flags if fl.kind == "H4B_all_yes"]
    print(f"[scan] {len(evs)} events, {len(rows)} markets in {time.time() - t0:.0f}s; "
          f"{len(hard)} riskless-if-true flags (H4A/H5), {len(soft)} conditional (H4B); snapshot {path}", flush=True)
    for fl in sorted(hard, key=lambda x: -x.dollars)[:15]:
        print(f"   {fl.kind:12s} {fl.event_ticker:40s} edge {fl.edge_per_set * 100:5.2f}c x {fl.max_sets:8.0f}"
              f" = ${fl.dollars:8.2f}", flush=True)
    return hard if args.riskless_only else flags


_STOP = False


def _request_stop(signum, _frame) -> None:
    global _STOP
    _STOP = True
    print(f"[scan] signal {signum}, stopping after the current step", flush=True)


def _sleep(seconds: float) -> bool:
    """Sleep up to `seconds`. Return True if a stop was requested."""
    end = time.time() + max(0.0, seconds)
    while time.time() < end:
        if _STOP:
            return True
        time.sleep(min(0.5, end - time.time()))
    return _STOP


def follow(k: Kalshi, args, fees: FeeCache, flags: list) -> None:
    """Re-check flagged events quickly and log how long each condition lasts."""
    live = {(fl.event_ticker, fl.kind): {"first": time.time(), "last": time.time(), "best": fl.dollars} for fl in flags}
    end = time.time() + args.follow
    while live and time.time() < end and not _STOP:
        if _sleep(args.recheck):
            break
        for (et, kind) in list(live):
            try:
                ev = k.get(f"/events/{et}", with_nested_markets="true")
                ev = {**ev["event"], "markets": ev.get("markets") or ev["event"].get("markets")}
            except KalshiError:
                continue
            mult = fees.taker_mult(ev.get("series_ticker", ""))
            now_flags = [fl for fl in check_event(ev, mult, args.min_edge) if fl.kind == kind and fl.dollars >= args.min_dollars]
            st = live[(et, kind)]
            if now_flags:
                st["last"] = time.time()
                st["best"] = max(st["best"], now_flags[0].dollars)
            else:
                dur = st["last"] - st["first"]
                _log_duration(args, et, kind, st, dur)
                live.pop((et, kind))
    for (et, kind), st in live.items():
        _log_duration(args, et, kind, st, st["last"] - st["first"], still_open=True)


def _log_duration(args, et, kind, st, dur, still_open=False):
    p = Path(args.out) / "flags"
    p.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)
    with open(p / f"{now.strftime('%Y-%m-%d')}.jsonl", "a") as fh:
        fh.write(json.dumps({"ts": now.isoformat(), "phase": "duration", "event_ticker": et, "kind": kind,
                             "seconds_at_least": round(dur, 1), "still_open_at_stop": still_open,
                             "best_dollars": round(st["best"], 2)}) + "\n")
    print(f"   [follow] {kind} {et}: lasted >= {dur:.0f}s{' (still open)' if still_open else ''}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["snapshot", "watch"])
    ap.add_argument("--out", default="data")
    ap.add_argument("--every", type=int, default=300, help="seconds between full passes (watch)")
    ap.add_argument("--recheck", type=float, default=2.0, help="seconds between re-checks of a flag (watch)")
    ap.add_argument("--follow", type=int, default=120, help="max seconds to follow each batch of flags (watch)")
    ap.add_argument("--duration", type=float, default=0,
                    help="stop watch after this many seconds (0 = until signal). The host unit uses 172800 (48h)")
    ap.add_argument("--min-edge", type=float, default=0.0, help="dollars per set after fees")
    ap.add_argument("--min-dollars", type=float, default=1.0, help="ignore flags worth less than this at top of book")
    ap.add_argument("--no-snapshot", action="store_true")
    ap.add_argument("--riskless-only", action="store_true", default=True,
                    help="follow only H4A/H5 flags in watch mode (H4B is still logged)")
    args = ap.parse_args()
    k = Kalshi()
    fees = FeeCache(k)
    if args.cmd == "snapshot":
        one_pass(k, args, fees)
        return
    signal.signal(signal.SIGINT, _request_stop)
    signal.signal(signal.SIGTERM, _request_stop)
    deadline = time.time() + args.duration if args.duration else None
    while not _STOP:
        if deadline is not None and time.time() >= deadline:
            print("[scan] duration reached", flush=True)
            return
        t0 = time.time()
        try:
            flags = one_pass(k, args, fees)
            if flags and not _STOP:
                follow(k, args, fees, flags)
        except KalshiError as e:
            print(f"[warn] {e}", file=sys.stderr)
        if _STOP:
            return
        if deadline is not None and time.time() >= deadline:
            print("[scan] duration reached", flush=True)
            return
        if _sleep(max(5, args.every - (time.time() - t0))):
            return


if __name__ == "__main__":
    main()
