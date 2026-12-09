"""H13 collector aligned to the draft pre-registration (section 4).

The draft is not on main. This module follows that text for windows, the
poll, and F5. It does not compute the data-implied probability ``p``.

Approach
--------
``p`` and the edge test (``C * VWAP_ask >= $50`` while walking asks) need the
Tier 1 / Tier 2 models. Those are specified to live under ``scanner/`` and are
not in this checkout, so this process cannot decide that a market qualifies.

It therefore collects raw top of book for every in-scope market on every
scheduled 15s poll, and full order books on a bounded rotation (at most four
per poll, round-robin, two-sided and not crossed). Qualification is computed
offline from those rows. ``qualified`` is null on purpose. Full books are not
fetched during the H1 window; the scheduled top-of-book poll still is.

Windows (section 4), close is each market's ``close_time``
----------------------------------------------------------
* KXTSAW: Friday 09:00 America/New_York of the market week until that market's
  close (Sunday 11:59 PM ET). Thursday's TSA count is the latest day public
  at the Sunday close. Wayback snapshots of tsa.gov for 1-8 Nov 2026 (one
  week) show that count appearing between Friday 06:15 and 20:15 ET, and the
  Kalshi TSAW rulebook says daily figures post by 9am ET the next day. 09:00
  is the rulebook time; the snapshots do not pin it inside that gap. Weekend
  counts are not posted until Monday, so the old Sunday-morning open is wrong.
  More weeks, including Thanksgiving week, are still unchecked.
* KXTSAD: 05:00 America/New_York on the New York date of ``close_time`` until
  ``close_time``. Not a stop at 12:00.
* KXHIGHNY and KXRAIN: 10:00 local standard time on the climate day until
  ``close_time``. Standard time is a fixed offset (EST/CST/MST/PST), not
  daylight time. KXHIGHNY is Eastern. KXRAIN uses the city suffix in section 2
  of the draft. The climate day is the local standard date of the close when
  the close is 10:00 or later, otherwise the previous date (the usual 01:00
  next-morning close).
* KXYTVIEWSW: from 00:00 America/New_York on the Monday after a proxy for
  "the week's first daily value is public", until ``close_time``. There is no
  YouTube feed here (draft question 9). The proxy treats Monday's value as
  public at Tuesday 00:00 New York, so the window opens the following Monday.
  Once open, the poll runs through close with no daytime cutoff.

F5 and the H1 window
--------------------
F5 is the share of scheduled polls that succeeded, per series, per ISO week
in UTC (Monday 00:00 through the next Monday). Scheduled polls are not
dropped because H1 is recording.

The H1 window is the last 120s of each UTC quarter-hour plus 20s after it:
140/900 of slots. Skipping them caps F5 at 84.4%, under the 95% bar in
section 7. That fraction does not change when KXTSAW's window gets longer,
because the skipped share is the same in every quarter-hour. H13 therefore
still makes the top-of-book poll in that window. Full-book calls wait. The
shared limiter allows other roles at most one Kalshi request per second then,
on top of the 0.15s global spacing. Friday through Sunday, KXTSAW is due
together with the weather series: three event reads per 15s is 0.2 req/s,
still inside the one-per-second cap.

A poll with an API error, a stale quote, a crossed book (yes bid above yes
ask), or a gap over 45s since the previous successful poll is logged with
``breaks_episode``. Missed slots are not filled in.

Endpoint: ``GET /events?series_ticker=...&status=open&with_nested_markets=true``.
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
GAP_BREAK_SECONDS = 45
FAULT_SECONDS = 30 * 60
COVERAGE_TARGET = 95.0
MAX_BOOKS_PER_POLL = 4
MIN_SLOTS_FOR_COVERAGE = 20
QUALIFICATION = "offline"

CORE_SERIES = ("KXTSAW", "KXTSAD", "KXHIGHNY", "KXRAIN", "KXYTVIEWSW")

_EAST, _CENT, _MTN, _PAC = -5, -6, -7, -8
# City suffix on KXRAIN tickers (draft section 2) -> standard-time offset.
RAIN_STANDARD_OFFSET = {
    "ABQ": _MTN, "ATL": _EAST, "AUS": _CENT, "BOS": _EAST, "CHI": _CENT, "CLE": _EAST,
    "CLL": _CENT, "CMH": _EAST, "DAL": _CENT, "DEN": _MTN, "DTW": _EAST, "HOU": _CENT,
    "IND": _EAST, "LV": _PAC, "LEX": _EAST, "LAX": _PAC, "SDF": _EAST, "MIA": _EAST,
    "MKE": _CENT, "MIN": _CENT, "NOLA": _CENT, "NYC": _EAST, "EWR": _EAST, "OKC": _CENT,
    "ORL": _EAST, "PHIL": _EAST, "PIT": _EAST, "PVD": _EAST, "SATX": _CENT, "SAN": _PAC,
    "SFO": _PAC, "SEA": _PAC, "SGF": _CENT, "STL": _CENT, "TPA": _EAST, "TTN": _EAST,
    "DC": _EAST, "WPB": _EAST,
}


def snap(ts: float, poll: int = POLL_SECONDS) -> float:
    return (int(ts) // poll) * poll


def _as_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def parse_time(value) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def iso_week_bounds(moment: datetime) -> tuple[datetime, datetime]:
    """Monday 00:00 UTC through the next Monday. Draft section 2, question 4."""
    moment = _as_utc(moment)
    monday = (moment - timedelta(days=moment.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return monday, monday + timedelta(days=7)


def f5_ceiling_if_h1_slots_skipped(pre: float = 120.0, grace: float = 20.0) -> float:
    """Best possible F5 if every H1-window slot is a missed scheduled poll."""
    return 1.0 - (pre + grace) / 900.0


def series_due(series: str, moment: datetime) -> bool:
    """True when this series owes a scheduled poll at ``moment``.

    The envelope covers every per-market window for the series. A market
    still has to pass ``market_in_window`` before its book is stored.
    """
    moment = _as_utc(moment)
    local = moment.astimezone(NY)
    utc = moment.astimezone(timezone.utc)
    if series == "KXTSAW":
        # Friday 09:00 New York through Sunday. Close is Sunday 23:59 ET.
        if local.weekday() == 4:
            return local.hour > 9 or local.hour == 9
        return local.weekday() in (5, 6)
    if series == "KXTSAD":
        return local.hour >= 5 and utc.hour < 12
    if series == "KXHIGHNY":
        minutes = utc.hour * 60 + utc.minute
        return minutes >= 15 * 60 or minutes < 7 * 60
    if series == "KXRAIN":
        minutes = utc.hour * 60 + utc.minute
        return minutes >= 15 * 60 or minutes < 10 * 60
    if series == "KXYTVIEWSW":
        if local.weekday() == 0:
            return True
        return local.weekday() == 1 and utc.hour < 18
    return False


def _fixed_tz(offset_hours: int) -> timezone:
    return timezone(timedelta(hours=offset_hours))


def _sunday_on_or_before(local: datetime) -> datetime:
    days = (local.weekday() + 1) % 7
    sunday = local - timedelta(days=days)
    return sunday.replace(hour=0, minute=0, second=0, microsecond=0)


def rain_offset(market: dict) -> tuple[int, bool]:
    ticker = str(market.get("ticker") or "")
    suffix = ticker.rsplit("-", 1)[-1].upper()
    if suffix in RAIN_STANDARD_OFFSET:
        return RAIN_STANDARD_OFFSET[suffix], False
    return _EAST, True


def window_open(series: str, market: dict, close: datetime) -> datetime | None:
    if series == "KXTSAW":
        # Friday 09:00 New York of the week that ends on the close's Sunday.
        local = close.astimezone(NY)
        sunday = _sunday_on_or_before(local)
        friday = (sunday - timedelta(days=2)).replace(hour=9, minute=0, second=0, microsecond=0)
        if friday >= close:
            friday -= timedelta(days=7)
        return friday
    if series == "KXTSAD":
        local = close.astimezone(NY)
        start = local.replace(hour=5, minute=0, second=0, microsecond=0)
        if start >= close:
            start -= timedelta(days=1)
        return start
    if series in {"KXHIGHNY", "KXRAIN"}:
        offset, _assumed = (_EAST, False) if series == "KXHIGHNY" else rain_offset(market)
        tz = _fixed_tz(offset)
        local = close.astimezone(tz)
        climate = local.date() if local.hour >= 10 else (local - timedelta(days=1)).date()
        return datetime(climate.year, climate.month, climate.day, 10, 0, tzinfo=tz)
    if series == "KXYTVIEWSW":
        local = close.astimezone(NY)
        sunday = _sunday_on_or_before(local)
        monday = sunday - timedelta(days=6)
        # Monday's chart value is treated as public at Tuesday 00:00 New York.
        published = (monday + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        opened = (published + timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
        return opened
    return None


def market_in_window(series: str, market: dict, moment: datetime) -> bool:
    moment = _as_utc(moment)
    close = parse_time(market.get("close_time"))
    if close is None or moment >= close:
        return False
    opened = window_open(series, market, close)
    if opened is None:
        return False
    return opened <= moment < close


def expected_slots(series: str, start: datetime, end: datetime, poll: int = POLL_SECONDS) -> list[float]:
    start, end = _as_utc(start), _as_utc(end)
    if end <= start:
        return []
    t = snap(start.timestamp(), poll)
    if t < start.timestamp():
        t += poll
    stop = end.timestamp()
    slots = []
    while t < stop:
        if series_due(series, datetime.fromtimestamp(t, timezone.utc)):
            slots.append(float(t))
        t += poll
    return slots


def accountable_seconds(series: str, t0: float, t1: float) -> float:
    """Seconds in [t0, t1) while the series owed a poll. H1 slots count."""
    if t1 <= t0:
        return 0.0
    total = 0.0
    t = t0
    while t < t1 - 1e-9:
        nxt = min(t + POLL_SECONDS, t1)
        if series_due(series, datetime.fromtimestamp(t, timezone.utc)):
            total += nxt - t
        t = nxt
    return total


def _is_success(row: dict, series: str) -> bool:
    if row.get("kind") not in (None, "heartbeat"):
        return False
    if row.get("series") != series or not row.get("ok"):
        return False
    if row.get("polled") is False:
        return False
    # Older builds logged a yield as ok without calling Kalshi. Those are misses.
    if row.get("yielded") and row.get("polled") is not True:
        return False
    return "scheduled_ts" in row


def coverage_report(heartbeats: list[dict], now: datetime, series_list=CORE_SERIES, *,
                    installed_at: datetime | None = None, pre: float = 120.0, grace: float = 20.0) -> dict:
    now = _as_utc(now)
    week_start, week_end = iso_week_bounds(now)
    end = min(week_end, now)
    if installed_at is not None:
        start = max(week_start, _as_utc(installed_at))
    else:
        stamps = [float(row["recv_ts"]) for row in heartbeats if row.get("recv_ts") is not None]
        start = datetime.fromtimestamp(min(stamps), timezone.utc) if stamps else week_start
        start = max(week_start, start)
    if start > end:
        start = end
    ceiling = f5_ceiling_if_h1_slots_skipped(pre, grace)
    series_out = {}
    for series in series_list:
        slots = expected_slots(series, start, end)
        beats = [row for row in heartbeats if _is_success(row, series)]
        covered = sum(1 for slot in slots if any(abs(float(row["scheduled_ts"]) - slot) <= POLL_SECONDS / 2 for row in beats))
        points = [start.timestamp()]
        points.extend(float(row.get("recv_ts") or row["scheduled_ts"]) for row in beats
                      if start.timestamp() <= float(row.get("recv_ts") or row["scheduled_ts"]) <= end.timestamp())
        points.append(end.timestamp())
        points = sorted(set(points))
        gaps = [accountable_seconds(series, a, b) for a, b in zip(points, points[1:])]
        max_gap = max(gaps) if gaps else 0.0
        pct = (100.0 * covered / len(slots)) if slots else None
        low = pct is not None and len(slots) >= MIN_SLOTS_FOR_COVERAGE and pct + 1e-9 < COVERAGE_TARGET
        series_out[series] = {
            "expected": len(slots),
            "observed": covered,
            "coverage_pct": None if pct is None else round(pct, 2),
            "max_gap_s": round(max_gap, 1),
            "fault_over_30min": max_gap > FAULT_SECONDS,
            "below_target": low,
        }
    return {
        "week_start_utc": week_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "week_kind": "iso_utc",
        "account_start_utc": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "f5_ceiling_if_h1_slots_skipped_pct": round(100 * ceiling, 2),
        "h1_window_polls_count_in_f5": True,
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
    return (
        _num(market.get("yes_bid_dollars")),
        _num(market.get("yes_ask_dollars")),
        _num(market.get("yes_bid_size_fp")),
        _num(market.get("yes_ask_size_fp")),
    )


def book_problems(market: dict, bid, ask, recv_ts: float, scheduled_ts: float, gap_s: float | None) -> list[str]:
    reasons = []
    if bid is not None and ask is not None and bid > 0 and ask > 0 and bid > ask:
        reasons.append("crossed")
    if recv_ts - scheduled_ts > GAP_BREAK_SECONDS:
        reasons.append("stale")
    quoted = parse_time(market.get("updated_time") or market.get("last_updated_time"))
    if quoted is not None and recv_ts - quoted.timestamp() > GAP_BREAK_SECONDS:
        reasons.append("stale")
    if gap_s is not None and gap_s > GAP_BREAK_SECONDS:
        reasons.append("gap")
    return reasons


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
                 max_books: int = MAX_BOOKS_PER_POLL, pre: float = 120.0, grace: float = 20.0):
        self.k = kalshi
        self.out = Path(out)
        self.series = tuple(series)
        self.clock = clock
        self.sleep = sleep
        self.max_books = max_books
        self.pre = pre
        self.grace = grace
        self._rr = 0
        self._buf: list[dict] = []
        self._flush_at = 0.0
        self._last_ok: dict[str, float] = {}
        self.stop = False
        self._polars = _parquet_writer()
        self._parquet_warned = False
        self.backoff = 1.0

    def _priority(self, now: float) -> bool:
        from recorder_h1.limiter import h1_priority
        return h1_priority(now, pre=self.pre, grace=self.grace)

    def _gap(self, series: str, now: float) -> float | None:
        previous = self._last_ok.get(series)
        if previous is None:
            return None
        return now - previous

    def _heartbeat(self, series: str, slot: float, now: float, *, ok: bool, books: bool,
                   n_markets: int, n_books: int, error: str | None, reasons: list[str], gap_s: float | None) -> dict:
        return {
            "kind": "heartbeat", "series": series, "scheduled_ts": slot, "recv_ts": now,
            "recv_et": _et(now), "ok": ok, "polled": True, "books_fetched": books,
            "yield_mode": "tob_only" if self._priority(slot) else "tob_and_rotation",
            "n_markets": n_markets, "n_books": n_books, "qualified": None,
            "qualification": QUALIFICATION, "error": error, "gap_s": None if gap_s is None else round(gap_s, 3),
            "break_reasons": reasons, "breaks_episode": bool(reasons) or not ok, "filled_in": False,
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
            "qualification": QUALIFICATION,
            "in_window": {series: series_due(series, moment) for series in self.series},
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

    def _events(self, series: str) -> list[dict]:
        markets = []
        for event in self.k.events(series_ticker=series, status="open", with_nested_markets="true", limit=200, max_pages=5):
            for market in event.get("markets") or []:
                row = dict(market)
                row.setdefault("event_ticker", event.get("event_ticker"))
                row.setdefault("series_ticker", event.get("series_ticker") or series)
                markets.append(row)
        return markets

    def poll_once(self, now: float | None = None) -> list[dict]:
        now = self.clock() if now is None else now
        self._ensure_installed(now)
        moment = datetime.fromtimestamp(now, timezone.utc)
        slot = snap(now)
        priority = self._priority(now)
        records: list[dict] = []
        rotation: list[tuple[str, dict]] = []
        books_for = {series: 0 for series in self.series}
        pending = []
        for series in self.series:
            if not series_due(series, moment):
                continue
            gap_s = self._gap(series, now)
            try:
                markets = self._events(series)
            except KalshiError as error:
                reasons = ["api_error"]
                if gap_s is not None and gap_s > GAP_BREAK_SECONDS:
                    reasons.append("gap")
                beat = self._heartbeat(series, slot, self.clock(), ok=False, books=False, n_markets=0, n_books=0,
                                       error=f"{error} ({getattr(error, 'reason', '')})", reasons=reasons, gap_s=gap_s)
                self._record(beat, heartbeat=True)
                records.append(beat)
                continue
            in_scope = [market for market in markets if market_in_window(series, market, moment)]
            series_reasons = ["gap"] if gap_s is not None and gap_s > GAP_BREAK_SECONDS else []
            for market in in_scope:
                bid, ask, bid_size, ask_size = quote(market)
                reasons = book_problems(market, bid, ask, now, slot, gap_s)
                offset, assumed = rain_offset(market) if series == "KXRAIN" else (_EAST, False)
                tob = {
                    "kind": "tob", "series": series, "ticker": market.get("ticker"),
                    "event_ticker": market.get("event_ticker"), "scheduled_ts": slot, "recv_ts": now,
                    "recv_et": _et(now), "yes_bid_dollars": bid, "yes_ask_dollars": ask,
                    "yes_bid_size_fp": bid_size, "yes_ask_size_fp": ask_size,
                    "strike_type": market.get("strike_type"), "floor_strike": market.get("floor_strike"),
                    "cap_strike": market.get("cap_strike"), "close_time": market.get("close_time"),
                    "rules_primary": market.get("rules_primary"), "status": market.get("status"),
                    "crossed": "crossed" in reasons, "stale": "stale" in reasons,
                    "break_reasons": reasons, "breaks_episode": bool(reasons), "filled_in": False,
                    "qualified": None, "qualification": QUALIFICATION,
                    "standard_offset_hours": offset if series in {"KXHIGHNY", "KXRAIN"} else None,
                    "standard_offset_assumed": assumed if series == "KXRAIN" else False,
                }
                self._record(tob)
                records.append(tob)
                if "crossed" not in reasons and bid and ask and ask > bid:
                    rotation.append((series, market))
            pending.append((series, len(in_scope), series_reasons, gap_s))
            self._last_ok[series] = self.clock()
        if not priority:
            for series, market in self._pick(rotation):
                ticker = market.get("ticker")
                try:
                    book = self.k.orderbook(ticker)
                except KalshiError as error:
                    rec = {"kind": "book_error", "series": series, "ticker": ticker, "scheduled_ts": slot,
                           "recv_ts": self.clock(), "recv_et": _et(self.clock()), "error": str(error)[:300],
                           "breaks_episode": True, "break_reasons": ["api_error"], "filled_in": False}
                    self._record(rec)
                    records.append(rec)
                    continue
                rec = {"kind": "book", "series": series, "ticker": ticker, "scheduled_ts": slot,
                       "recv_ts": self.clock(), "recv_et": _et(self.clock()),
                       "yes_dollars": (book or {}).get("yes_dollars") or [],
                       "no_dollars": (book or {}).get("no_dollars") or [],
                       "filled_in": False, "qualification": QUALIFICATION}
                self._record(rec)
                records.append(rec)
                books_for[series] = books_for.get(series, 0) + 1
        for series, n_markets, reasons, gap_s in pending:
            # A crossed or stale book on any market in the poll breaks episodes.
            market_reasons = []
            for rec in records:
                if rec.get("kind") == "tob" and rec.get("series") == series:
                    market_reasons.extend(rec.get("break_reasons") or [])
            merged = list(dict.fromkeys([*reasons, *market_reasons]))
            beat = self._heartbeat(series, slot, self.clock(), ok=True, books=not priority and books_for.get(series, 0) > 0,
                                   n_markets=n_markets, n_books=books_for.get(series, 0), error=None,
                                   reasons=merged, gap_s=gap_s)
            self._record(beat, heartbeat=True)
            records.append(beat)
        self._touch_alive(self.clock())
        self._maybe_flush()
        return [rec for rec in records if "_pending_heartbeat" not in rec]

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
        if isinstance(value, (str, int, float, bool)) or value is None:
            flat[key] = value
        else:
            flat[key] = json.dumps(value, default=str)
    return flat


def read_heartbeats(path: Path) -> list[dict]:
    rows = []
    files = []
    if path.is_file():
        files.append(path)
    if path.parent.is_dir():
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
    parser.add_argument("--once", action="store_true", help="poll once and exit (for a smoke check)")
    args = parser.parse_args()
    series = tuple(part.strip().upper() for part in args.series.split(",") if part.strip())
    unknown = [name for name in series if name not in CORE_SERIES]
    if unknown:
        parser.error(f"no window defined for {unknown}")
    out = Path(args.out)
    shared = Path("/var/lib/prediction-research/run")
    if "PR_RATE_STATE" not in os.environ:
        if shared.is_dir() and os.access(shared, os.W_OK):
            os.environ["PR_RATE_STATE"] = str(shared / "kalshi-rate.json")
        else:
            os.environ["PR_RATE_STATE"] = str(out / "kalshi-rate.json")
    collector = H13Collector(Kalshi(authenticate=False), out, series, max_books=args.max_books)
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
