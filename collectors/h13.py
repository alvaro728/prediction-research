"""H13 collector: top of book for partly-observed Kalshi series, full books when a market qualifies.

There is no H13 pre-registration in the repo (research/preregistrations/H13.md is absent).
The market-discovery note names KXTSAW, KXTSAD, KXHIGHNY, KXRAIN, and KXYTVIEWSW.
This collector implements the conservative reading below. Assumptions are listed
in the module docstring and in the host README.

Assumptions
-----------
* All five series are core, including KXYTVIEWSW. The discovery note treats it
  as part of the H13 set ("at any point" daily views can settle YES early).
* Every open market in a series is in scope during that series' New York window.
  Nothing is dropped for being far from the strike.
* Windows are America/New_York, end-exclusive, and are the coverage SLA. Time
  outside a window is not a gap. The windows are when a public partial print
  can move the book, not the market's whole life:

  KXTSAW      08:00-24:00   weekly TSA average; morning posts through the Sunday
                            close (04:59 UTC, which is 23:59 EST)
  KXTSAD      05:00-12:00   daily TSA count; the market is still open in the
                            morning the print is due
  KXHIGHNY    12:00-02:00   after a typical afternoon high, through the ~01:00 ET
                            close (the window crosses midnight)
  KXRAIN      08:00-01:00   local rain day through the midnight-ET close
  KXYTVIEWSW  10:00-22:00   hours when a daily YouTube Charts print shows up

* "$50 depth" means the thinner side of the top of book has at least $50 of
  premium (contracts times price). Missing sizes do not qualify. A qualified
  market gets a full order book (no depth cap; Kalshi's ladder is cents).
  At most four full books are fetched per 15s cycle, round-robin, so a large
  ladder cannot spend the host rate budget.
* Top of book comes from the markets list (one request per series), not from
  a per-market book call.
* Coverage for the current New York week (Monday 00:00 through now) ignores
  slots that fall in the H1 priority window (last 120s of each UTC quarter-hour,
  plus 20s after the boundary). Those slots are yielded on purpose so the
  15-minute recorder keeps its one-second book cadence. Counting them as misses
  would make the 95% bar impossible. Accounting starts at max(week start,
  installed_at), so a mid-week install is not charged for earlier hours.
* A fault is more than 30 minutes of in-window, non-priority time with no
  successful poll. The 95% bar is separate and is applied once a series has
  at least 20 expected slots in the accounting span.
* JSONL is the source of truth. Parquet is a periodic flush of the same rows
  when polars imports. A missing parquet wheel does not stop collection.
* Kalshi calls go through prlib.kalshi. With PR_RATE_BUDGET=1 they share the
  host limiter (0.15s spacing, 429 cooldown 2s doubling to 30s) and yield
  during the H1 window even if this loop is late to notice it.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from prlib.kalshi import Kalshi, KalshiError

NY = ZoneInfo("America/New_York")
POLL_SECONDS = 15
FAULT_SECONDS = 30 * 60
COVERAGE_TARGET = 95.0
QUALIFY_MIN_DOLLARS = 50.0
MAX_BOOKS_PER_POLL = 4
MIN_SLOTS_FOR_COVERAGE = 20

# (start_minute, end_minute) from local midnight, end exclusive. A range with
# end <= start is not used; overnight series are two ranges instead.
CORE_SERIES = ("KXTSAW", "KXTSAD", "KXHIGHNY", "KXRAIN", "KXYTVIEWSW")
WINDOWS_MINUTES = {
    "KXTSAW": ((8 * 60, 24 * 60),),
    "KXTSAD": ((5 * 60, 12 * 60),),
    "KXHIGHNY": ((12 * 60, 24 * 60), (0, 2 * 60)),
    "KXRAIN": ((8 * 60, 24 * 60), (0, 1 * 60)),
    "KXYTVIEWSW": ((10 * 60, 22 * 60),),
}


def local_minutes(moment: datetime) -> int:
    local = moment.astimezone(NY)
    return local.hour * 60 + local.minute


def in_series_window(series: str, moment: datetime) -> bool:
    minute = local_minutes(moment)
    for start, end in WINDOWS_MINUTES.get(series, ()):
        if start <= minute < end:
            return True
    return False


def snap(ts: float, poll: int = POLL_SECONDS) -> float:
    return (int(ts) // poll) * poll


def week_bounds(moment: datetime) -> tuple[datetime, datetime]:
    local = moment.astimezone(NY)
    monday = (local - timedelta(days=local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    start = monday.astimezone(timezone.utc)
    return start, start + timedelta(days=7)


def _as_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _priority(ts: float, pre: float, grace: float) -> bool:
    from recorder_h1.limiter import h1_priority
    return h1_priority(ts, pre=pre, grace=grace)


def expected_slots(series: str, start: datetime, end: datetime, pre: float = 120.0, grace: float = 20.0,
                   poll: int = POLL_SECONDS) -> list[float]:
    start, end = _as_utc(start), _as_utc(end)
    if end <= start:
        return []
    t = snap(start.timestamp(), poll)
    if t < start.timestamp():
        t += poll
    stop = end.timestamp()
    slots = []
    while t < stop:
        moment = datetime.fromtimestamp(t, timezone.utc)
        if in_series_window(series, moment) and not _priority(t, pre, grace):
            slots.append(float(t))
        t += poll
    return slots


def accountable_seconds(series: str, t0: float, t1: float, pre: float = 120.0, grace: float = 20.0) -> float:
    """In-window seconds in [t0, t1) that are not inside an H1 priority window."""
    if t1 <= t0:
        return 0.0
    total = 0.0
    t = t0
    while t < t1 - 1e-9:
        nxt = min(t + POLL_SECONDS, t1)
        moment = datetime.fromtimestamp(t, timezone.utc)
        if in_series_window(series, moment) and not _priority(t, pre, grace):
            total += nxt - t
        t = nxt
    return total


def _successes(heartbeats: list[dict], series: str) -> list[dict]:
    rows = []
    for row in heartbeats:
        if row.get("kind") not in (None, "heartbeat"):
            continue
        if row.get("series") != series or not row.get("ok") or row.get("yielded"):
            continue
        if "scheduled_ts" not in row:
            continue
        rows.append(row)
    rows.sort(key=lambda row: float(row["scheduled_ts"]))
    return rows


def coverage_report(heartbeats: list[dict], now: datetime, series_list=CORE_SERIES, *,
                    installed_at: datetime | None = None, pre: float = 120.0, grace: float = 20.0) -> dict:
    now = _as_utc(now)
    week_start, week_end = week_bounds(now)
    end = min(week_end, now)
    if installed_at is not None:
        start = max(week_start, _as_utc(installed_at))
    else:
        stamps = [float(row["recv_ts"]) for row in heartbeats if row.get("recv_ts") is not None]
        start = datetime.fromtimestamp(min(stamps), timezone.utc) if stamps else week_start
        start = max(week_start, start)
    if start > end:
        start = end
    series_out = {}
    for series in series_list:
        slots = expected_slots(series, start, end, pre=pre, grace=grace)
        beats = _successes(heartbeats, series)
        covered = 0
        for slot in slots:
            if any(abs(float(row["scheduled_ts"]) - slot) <= POLL_SECONDS / 2 for row in beats):
                covered += 1
        points = [start.timestamp()]
        points.extend(float(row.get("recv_ts") or row["scheduled_ts"]) for row in beats
                      if start.timestamp() <= float(row.get("recv_ts") or row["scheduled_ts"]) <= end.timestamp())
        points.append(end.timestamp())
        points = sorted(set(points))
        gaps = [accountable_seconds(series, a, b, pre, grace) for a, b in zip(points, points[1:])]
        max_gap = max(gaps) if gaps else 0.0
        pct = (100.0 * covered / len(slots)) if slots else None
        low = pct is not None and len(slots) >= MIN_SLOTS_FOR_COVERAGE and pct + 1e-9 < COVERAGE_TARGET
        fault = max_gap > FAULT_SECONDS
        series_out[series] = {
            "expected": len(slots),
            "observed": covered,
            "coverage_pct": None if pct is None else round(pct, 2),
            "max_gap_s": round(max_gap, 1),
            "fault_over_30min": fault,
            "below_target": low,
        }
    return {
        "week_start_et": week_start.astimezone(NY).date().isoformat(),
        "account_start_utc": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "series": series_out,
    }


def _num(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def quote(market: dict) -> tuple[float | None, float | None, float | None, float | None]:
    bid = _num(market.get("yes_bid_dollars"))
    if bid is None:
        bid = _num(market.get("yes_bid"))
    ask = _num(market.get("yes_ask_dollars"))
    if ask is None:
        ask = _num(market.get("yes_ask"))
    bid_size = _num(market.get("yes_bid_size_fp"))
    if bid_size is None:
        bid_size = _num(market.get("yes_bid_size"))
    ask_size = _num(market.get("yes_ask_size_fp"))
    if ask_size is None:
        ask_size = _num(market.get("yes_ask_size"))
    return bid, ask, bid_size, ask_size


def qualifies(bid, ask, bid_size, ask_size, min_dollars: float = QUALIFY_MIN_DOLLARS) -> bool:
    if bid is None or ask is None or bid <= 0 or ask <= 0 or ask <= bid:
        return False
    if bid_size is None or ask_size is None or bid_size <= 0 or ask_size <= 0:
        return False
    return min(bid * bid_size, ask * ask_size) >= min_dollars


def _et(ts: float) -> str:
    return datetime.fromtimestamp(ts, NY).isoformat(timespec="seconds")


def _append(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, separators=(",", ":"), default=str) + "\n")


def _parquet_writer():
    try:
        import polars as pl
    except ImportError:
        return None
    return pl


class H13Collector:
    def __init__(self, kalshi, out: Path, series=CORE_SERIES, *, clock=time.time, sleep=time.sleep,
                 max_books: int = MAX_BOOKS_PER_POLL, min_dollars: float = QUALIFY_MIN_DOLLARS,
                 pre: float = 120.0, grace: float = 20.0):
        self.k = kalshi
        self.out = Path(out)
        self.series = tuple(series)
        self.clock = clock
        self.sleep = sleep
        self.max_books = max_books
        self.min_dollars = min_dollars
        self.pre = pre
        self.grace = grace
        self._rr = 0
        self._buf: list[dict] = []
        self._flush_at = 0.0
        self.stop = False
        self._polars = _parquet_writer()
        self._parquet_warned = False
        self.backoff = 1.0

    def _heartbeat(self, series: str, slot: float, now: float, *, ok: bool, yielded: bool,
                   n_markets: int, n_qualified: int, n_books: int, error: str | None) -> dict:
        return {
            "kind": "heartbeat", "series": series, "scheduled_ts": slot, "recv_ts": now,
            "recv_et": _et(now), "ok": ok, "yielded": yielded, "n_markets": n_markets,
            "n_qualified": n_qualified, "n_books": n_books, "error": error,
        }

    def _record(self, record: dict, *, heartbeat: bool = False) -> None:
        day = datetime.fromtimestamp(record["recv_ts"], timezone.utc).strftime("%Y-%m-%d")
        _append(self.out / "jsonl" / f"{day}.jsonl", record)
        if heartbeat or record.get("kind") == "heartbeat":
            _append(self.out / "heartbeat.jsonl", record)
        if self._polars is not None and record.get("kind") in {"tob", "book", "heartbeat"}:
            self._buf.append(record)

    def _touch_alive(self, now: float) -> None:
        moment = datetime.fromtimestamp(now, timezone.utc)
        body = {
            "pid": os.getpid(),
            "updated_utc": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "updated_et": _et(now),
            "in_window": {series: in_series_window(series, moment) for series in self.series},
        }
        path = self.out / "alive.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(body, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, path)

    def _ensure_installed(self, now: float) -> None:
        path = self.out / "installed_at"
        if path.exists():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{now:.3f}\n", encoding="utf-8")

    def poll_once(self, now: float | None = None) -> list[dict]:
        now = self.clock() if now is None else now
        self._ensure_installed(now)
        moment = datetime.fromtimestamp(now, timezone.utc)
        slot = snap(now)
        records: list[dict] = []
        pending: list[tuple[str, dict]] = []
        books_for = {series: 0 for series in self.series}
        for series in self.series:
            if not in_series_window(series, moment):
                continue
            if _priority(now, self.pre, self.grace):
                rec = self._heartbeat(series, slot, now, ok=True, yielded=True, n_markets=0,
                                      n_qualified=0, n_books=0, error=None)
                self._record(rec, heartbeat=True)
                records.append(rec)
                continue
            try:
                markets = list(self.k.markets(series_ticker=series, status="open", limit=200, max_pages=5))
            except KalshiError as error:
                rec = self._heartbeat(series, slot, self.clock(), ok=False, yielded=False, n_markets=0,
                                      n_qualified=0, n_books=0, error=f"{error} ({getattr(error, 'reason', '')})")
                self._record(rec, heartbeat=True)
                records.append(rec)
                continue
            qualified = 0
            for market in markets:
                bid, ask, bid_size, ask_size = quote(market)
                good = qualifies(bid, ask, bid_size, ask_size, self.min_dollars)
                tob = {
                    "kind": "tob", "series": series, "ticker": market.get("ticker"),
                    "event_ticker": market.get("event_ticker"), "scheduled_ts": slot,
                    "recv_ts": now, "recv_et": _et(now), "yes_bid": bid, "yes_ask": ask,
                    "yes_bid_size": bid_size, "yes_ask_size": ask_size,
                    "spread": None if bid is None or ask is None else round(ask - bid, 4),
                    "qualified": good, "close_time": market.get("close_time"),
                    "status": market.get("status"),
                }
                self._record(tob)
                records.append(tob)
                if good:
                    qualified += 1
                    pending.append((series, market))
            # Heartbeat is written after books so n_books is filled in below.
            records.append({"_pending_heartbeat": series, "n_markets": len(markets), "n_qualified": qualified})
        picks = self._pick(pending)
        for series, market in picks:
            ticker = market.get("ticker")
            try:
                book = self.k.orderbook(ticker)
            except KalshiError as error:
                rec = {"kind": "book_error", "series": series, "ticker": ticker, "scheduled_ts": slot,
                       "recv_ts": self.clock(), "recv_et": _et(self.clock()), "error": str(error)[:300]}
                self._record(rec)
                records.append(rec)
                continue
            rec = {"kind": "book", "series": series, "ticker": ticker, "scheduled_ts": slot,
                   "recv_ts": self.clock(), "recv_et": _et(self.clock()),
                   "yes": (book or {}).get("yes_dollars") or [], "no": (book or {}).get("no_dollars") or []}
            self._record(rec)
            records.append(rec)
            books_for[series] = books_for.get(series, 0) + 1
        finished = []
        for rec in records:
            if "_pending_heartbeat" not in rec:
                finished.append(rec)
                continue
            series = rec["_pending_heartbeat"]
            beat = self._heartbeat(series, slot, self.clock(), ok=True, yielded=False,
                                   n_markets=rec["n_markets"], n_qualified=rec["n_qualified"],
                                   n_books=books_for.get(series, 0), error=None)
            self._record(beat, heartbeat=True)
            finished.append(beat)
        self._touch_alive(self.clock())
        self._maybe_flush()
        return finished

    def _pick(self, pending: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
        if not pending or self.max_books <= 0:
            return []
        start = self._rr % len(pending)
        count = min(self.max_books, len(pending))
        self._rr += count
        return [pending[(start + i) % len(pending)] for i in range(count)]

    def _maybe_flush(self) -> None:
        now = self.clock()
        if len(self._buf) >= 2000 or (self._buf and now >= self._flush_at):
            self.flush()
            self._flush_at = now + 300

    def flush(self) -> None:
        if not self._buf or self._polars is None:
            self._buf.clear()
            return
        groups: dict[tuple[str, str], list[dict]] = {}
        for rec in self._buf:
            day = datetime.fromtimestamp(rec["recv_ts"], timezone.utc).strftime("%Y-%m-%d")
            groups.setdefault((day, str(rec.get("series") or "none")), []).append(rec)
        self._buf.clear()
        for (day, series), rows in groups.items():
            flat = [_flat(row) for row in rows]
            path = self.out / "parquet" / f"date={day}" / f"series={series}" / f"part-{int(self.clock() * 1000)}.parquet"
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                self._polars.DataFrame(flat).write_parquet(path, compression="zstd")
            except Exception as error:
                if not self._parquet_warned:
                    print(f"[h13] parquet flush failed ({type(error).__name__}: {error}); jsonl is complete", flush=True)
                    self._parquet_warned = True

    def _sleep(self, seconds: float) -> None:
        end = self.clock() + seconds
        while not self.stop and self.clock() < end:
            self.sleep(min(1.0, end - self.clock()))

    def run(self, max_polls: int | None = None) -> None:
        n = 0
        try:
            while not self.stop:
                records = self.poll_once()
                n += 1
                failed = [row for row in records if row.get("kind") == "heartbeat" and row.get("ok") is False]
                if max_polls is not None and n >= max_polls:
                    break
                if failed:
                    delay = min(60.0, max(2.0, self.backoff))
                    self.backoff = min(60.0, max(2.0, self.backoff * 2))
                    print(f"[h13] {_et(self.clock())} poll failed ({failed[0].get('error')}); sleeping {delay:.0f}s", flush=True)
                    self._sleep(delay)
                else:
                    self.backoff = 1.0
                    nxt = snap(self.clock()) + POLL_SECONDS
                    self._sleep(max(0.0, nxt - self.clock()))
        finally:
            self.flush()


def _flat(record: dict) -> dict:
    flat = {}
    for key, value in record.items():
        if key in {"yes", "no"}:
            flat[key + "_json"] = json.dumps(value)
        elif isinstance(value, (str, int, float, bool)) or value is None:
            flat[key] = value
        else:
            flat[key] = json.dumps(value, default=str)
    return flat


def read_heartbeats(path: Path) -> list[dict]:
    rows = []
    files = []
    if path.is_file():
        files.append(path)
    files.extend(sorted(path.parent.glob(path.name + "*")))
    seen = set()
    for candidate in files:
        if candidate in seen or not candidate.is_file():
            continue
        seen.add(candidate)
        opener = path_open(candidate)
        try:
            with opener(candidate, "rt", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rows.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        except OSError:
            continue
    return rows


def path_open(path: Path):
    import gzip
    if path.suffix == ".gz":
        return gzip.open
    return open


def _install_signals(collector: H13Collector) -> None:
    def stop(signum, _frame):
        collector.stop = True
        print(f"[h13] signal {signum}, flushing", flush=True)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)


def main() -> None:
    os.environ.setdefault("PR_RATE_BUDGET", "1")
    os.environ.setdefault("PR_RATE_ROLE", "h13")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=os.environ.get("H13_OUT", "/var/lib/prediction-research/data/h13"))
    parser.add_argument("--series", default=os.environ.get("H13_SERIES", ",".join(CORE_SERIES)))
    parser.add_argument("--max-books", type=int, default=MAX_BOOKS_PER_POLL)
    parser.add_argument("--min-dollars", type=float, default=QUALIFY_MIN_DOLLARS)
    parser.add_argument("--once", action="store_true", help="poll once and exit (for a smoke check)")
    args = parser.parse_args()
    series = tuple(part.strip().upper() for part in args.series.split(",") if part.strip())
    unknown = [name for name in series if name not in WINDOWS_MINUTES]
    if unknown:
        parser.error(f"no window defined for {unknown}")
    out = Path(args.out)
    shared = Path("/var/lib/prediction-research/run")
    if "PR_RATE_STATE" not in os.environ:
        if shared.is_dir() and os.access(shared, os.W_OK):
            os.environ["PR_RATE_STATE"] = str(shared / "kalshi-rate.json")
        else:
            os.environ["PR_RATE_STATE"] = str(out / "kalshi-rate.json")
    collector = H13Collector(Kalshi(authenticate=False), out, series, max_books=args.max_books,
                             min_dollars=args.min_dollars)
    if args.once:
        rows = collector.poll_once()
        collector.flush()
        beats = [row for row in rows if row.get("kind") == "heartbeat"]
        print(f"[h13] {_et(time.time())} one poll, {len(beats)} series heartbeats", flush=True)
        return
    _install_signals(collector)
    print(f"[h13] {_et(time.time())} collecting {', '.join(series)} -> {out}", flush=True)
    collector.run()


if __name__ == "__main__":
    main()
