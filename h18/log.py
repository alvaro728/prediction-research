"""Daily H18 snapshot.

  python -m h18.log --out data

Writes data/h18/<YYYY-MM-DD>/snapshot_<HHMMSS>.json. Kalshi market data is
public. CME FedWatch is included only when CME_FEDWATCH_CLIENT_ID and
CME_FEDWATCH_CLIENT_SECRET, or CME_FEDWATCH_ACCESS_TOKEN, are set. Otherwise
the file records the gap and the Kalshi books are still saved.

A GitHub Action runs this at 14:30 UTC, the same clock as the H4/H5 scan.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from pathlib import Path

from prlib.kalshi import Kalshi, KalshiError

from h18 import SERIES
from h18.fedwatch import fetch_fedwatch, fetch_target
from h18.snapshot import build_document, market_row, write_snapshot


def execute(out: Path, kalshi, env: dict, *, get=None, post=None, fred_get=None,
            now: dt.datetime | None = None) -> tuple[Path | None, int]:
    now = now or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    snap_ns = int(now.timestamp() * 1_000_000_000)
    try:
        raw = [
            m for m in kalshi.markets(status="open", series_ticker=SERIES, limit=1000)
            if str(m.get("ticker") or "").startswith(SERIES)
        ]
    except KalshiError as e:
        print(f"[h18] Kalshi markets failed: {e}", file=sys.stderr)
        return None, 1
    raw.sort(key=lambda m: str(m.get("ticker") or ""))
    if not raw:
        print("[h18] no open KXFEDDECISION markets", file=sys.stderr)
        return None, 1
    series, series_error = _series(kalshi)
    rows = []
    for m in raw:
        ticker = m.get("ticker")
        try:
            ob = kalshi.orderbook(ticker)
            err = None
        except KalshiError as e:
            ob, err = None, str(e)
        rows.append(market_row(m, ob, err, _receipt_ns(kalshi, now)))
    fedwatch = fetch_fedwatch(env, get=get, post=post)
    if fedwatch.get("available"):
        target = fetch_target(fred_get)
    else:
        target = {
            "available": False,
            "reason": "not_requested",
            "detail": "FRED DFEDTARU/DFEDTARL is read only after a FedWatch payload arrives.",
        }
    doc = build_document(rows, series, fedwatch, target, snap_ns, series_error)
    path = write_snapshot(doc, out, now)
    s = doc["summary"]
    fw = "available" if fedwatch.get("available") else f"unavailable ({fedwatch.get('reason')})"
    print(
        f"[h18] {s['markets']} markets, {s['events']} events, books {s['books_ok']}/{s['markets']}; "
        f"fedwatch {fw}; checks {s['checks']}; snapshot {path}",
        flush=True,
    )
    if not fedwatch.get("available"):
        print(f"::warning title=H18 FedWatch::{fedwatch.get('reason')}: {fedwatch.get('detail')}", flush=True)
    if s["books_ok"] == 0:
        print("[h18] every order book request failed", file=sys.stderr)
        return path, 1
    return path, 0


def _series(kalshi):
    try:
        return kalshi.series(SERIES), None
    except KalshiError as e:
        return None, str(e)


def _receipt_ns(kalshi, now: dt.datetime) -> int:
    ns = getattr(kalshi, "response_received_at_ns", None)
    if isinstance(ns, int):
        return ns
    return int(now.timestamp() * 1_000_000_000)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="data", help="directory for h18/<date>/snapshot_*.json")
    args = ap.parse_args(argv)
    try:
        _path, code = execute(Path(args.out), Kalshi(authenticate=False), os.environ)
    except KalshiError as e:
        print(f"[h18] Kalshi error: {e}", file=sys.stderr)
        return 1
    return code


if __name__ == "__main__":
    sys.exit(main())
