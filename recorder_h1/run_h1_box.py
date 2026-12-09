"""Host wrapper around Hugo's REST recorder (record_15m.py at 9298767, unmodified).

The recorder itself is not edited. This process changes three things, matching
the workbench run that completed 2 windows x 4 coins at 120/120 book slots
with all 4 settlements and zero 429s:

  1. Every Kalshi REST call shares one budget: at least 0.15s between request
     starts (about 6.6 req/s) and, on HTTP 429, a global cooldown of 2s that
     doubles up to 30s. On this checkout prlib.kalshi.Kalshi.get takes the
     slot itself (uses_shared_budget). Against a pure 9298767 tree, this file
     subclasses Kalshi the way the workbench wrapper did. H13 and the scanner
     use the same file-backed budget, so the host stays under one ceiling.
     H1 is the only role allowed to call Kalshi in the last 120s of each
     quarter-hour (plus 20s after the boundary).
  2. About 8s after each close, save the official 1-second index series from
     /live_data/events/{event} as kind=index_series.
  3. A heartbeat thread rewrites status.json every 30s.

Public GET only. The supervisor unsets Kalshi key variables before launch.
Log lines are prefixed with America/New_York timestamps. JSONL receipt times
stay UTC, which is what the recorder writes.

Usage:
  PR_REPO=/opt/prediction-research python recorder_h1/run_h1_box.py --mode rest \\
      --coins BTC,ETH,SOL,XRP --pre 120 --depth 20 --settlement-timeout 300 \\
      --out /var/lib/prediction-research/data/h1
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")


def _limiter():
    path = Path(__file__).resolve().parent / "limiter.py"
    spec = importlib.util.spec_from_file_location("pr_h1_limiter", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


limiter = _limiter()


class _EtStream(io.TextIOBase):
    """Prefix each log line with an ET timestamp. Record payloads are unchanged."""

    def __init__(self, underlying):
        self._u = underlying
        self._buf = ""

    def write(self, text):
        self._buf += text
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            stamp = datetime.now(NY).strftime("%Y-%m-%d %H:%M:%S %Z")
            self._u.write(f"[{stamp}] {line}\n")
        self._u.flush()
        return len(text)

    def flush(self):
        if self._buf:
            stamp = datetime.now(NY).strftime("%Y-%m-%d %H:%M:%S %Z")
            self._u.write(f"[{stamp}] {self._buf}")
            self._buf = ""
        self._u.flush()


def resolve_repo() -> Path:
    env = os.environ.get("PR_REPO")
    if env:
        repo = Path(env).resolve()
    else:
        repo = Path(__file__).resolve().parents[1]
    if not (repo / "recorder" / "record_15m.py").is_file():
        sys.exit(f"PR_REPO={repo} has no recorder/record_15m.py (need the 9298767 recorder)")
    return repo


def make_limited(kalshi_cls, error_cls):
    """Subclass used only when the imported Kalshi does not already share the budget."""

    class LimitedKalshi(kalshi_cls):
        def get(self, path, **params):
            limiter.acquire("h1")
            try:
                out = super().get(path, **params)
            except error_cls as error:
                if getattr(error, "reason", "") == "http_429":
                    cooldown = limiter.report_429()
                    print(f"[limiter] 429 on {path}; global cooldown {cooldown:.0f}s", flush=True)
                else:
                    limiter.report_error()
                raise
            limiter.report_ok()
            return out

    return LimitedKalshi


def install(recorder, kalshi_cls, error_cls):
    """Patch rest_client and collect_settlements. Return the client class in use."""
    os.environ.setdefault("PR_RATE_BUDGET", "1")
    os.environ.setdefault("PR_RATE_ROLE", "h1")
    if getattr(kalshi_cls, "uses_shared_budget", False):
        client_cls = kalshi_cls
    else:
        client_cls = make_limited(kalshi_cls, error_cls)

    def rest_client():
        return client_cls(authenticate=False, timeout=2, max_attempts=1)

    recorder.rest_client = rest_client
    original = recorder.collect_settlements

    def index_series(sink, markets, close):
        client = client_cls(authenticate=False, timeout=8, max_attempts=3)
        recorder.wait_until(close + 8)
        events = sorted({market["event_ticker"] for market in markets})
        for event in events:
            coin = next(market["_coin"] for market in markets if market["event_ticker"] == event)
            for attempt in range(4):
                if recorder.STOP.is_set():
                    return
                try:
                    raw = client.get(f"/live_data/events/{event}", range="15min")
                    details = (raw.get("live_data") or {}).get("details") or {}
                    points = details.get("timeseries")
                    sink.write({
                        "kind": "index_series", "event": event, "coin": coin, "close_ts": close,
                        "index_id": recorder.CFB_INDEX[coin], "maturity_ts_ms": details.get("maturity_ts_ms"),
                        "n_points": len(points) if isinstance(points, list) else None,
                        "benchmark": "official_index_live_data", "raw": raw,
                    })
                    break
                except Exception as error:
                    print(f"[index] {event} attempt {attempt}: {error}", flush=True)
                    recorder.STOP.wait(5)
            else:
                sink.write({"kind": "index_series_error", "event": event, "coin": coin, "close_ts": close})

    def collect_settlements(sink, markets, close, timeout):
        thread = threading.Thread(target=index_series, args=(sink, markets, close), daemon=True)
        thread.start()
        try:
            original(sink, markets, close, timeout)
        finally:
            thread.join(timeout=60)

    recorder.collect_settlements = collect_settlements
    return client_cls


def _heartbeat(path: str) -> None:
    while True:
        try:
            body = {
                "pid": os.getpid(),
                "updated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "updated_et": datetime.now(NY).isoformat(timespec="seconds"),
                "limiter": limiter.snapshot(),
                "min_spacing_s": limiter.min_spacing(),
                "argv": sys.argv[1:],
            }
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(body, handle)
            os.replace(tmp, path)
        except Exception:
            pass
        time.sleep(30)


def main() -> None:
    sys.stdout = _EtStream(sys.stdout)
    sys.stderr = _EtStream(sys.stderr)
    repo = resolve_repo()
    sys.path.insert(0, str(repo))
    from prlib.kalshi import Kalshi, KalshiError
    from recorder import record_15m as recorder

    install(recorder, Kalshi, KalshiError)
    out = "data/raw/h1"
    if "--out" in sys.argv:
        out = sys.argv[sys.argv.index("--out") + 1]
    os.makedirs(out, exist_ok=True)
    if "PR_RATE_STATE" not in os.environ:
        shared = Path("/var/lib/prediction-research/run")
        if shared.is_dir() and os.access(shared, os.W_OK):
            os.environ["PR_RATE_STATE"] = str(shared / "kalshi-rate.json")
        else:
            os.environ["PR_RATE_STATE"] = str(Path(out).resolve().parent / "kalshi-rate.json")
    threading.Thread(target=_heartbeat, args=(os.path.join(out, "status.json"),), daemon=True).start()
    recorder.main()


if __name__ == "__main__":
    main()
