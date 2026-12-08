"""One Kalshi request budget for every collector on the host.

The workbench wrapper spaced every Kalshi call in the H1 process at least
0.15s apart (about 6.6 requests/second) and, on HTTP 429, paused the whole
process for 2s, then 4s, up to 30s. This module is that same budget, stored
in a file so the H1 recorder, the H13 collector, and the scanner share it.

Coinbase and Kraken calls are not Kalshi traffic and do not take a slot.
During the last PR_H1_PRE_SECONDS of each UTC quarter-hour (default 120),
plus PR_H1_GRACE_SECONDS after the boundary (default 20), H1 is uncapped
apart from the 0.15s spacing. Every other role may take at most one request
per second. That keeps the 15-minute book polls ahead of H13 without
dropping H13's scheduled polls, which F5 counts.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

MIN_SPACING_DEFAULT = 0.15
COOLDOWN_BASE = 2.0
COOLDOWN_MAX = 30.0
QUARTER = 900.0
CLOCK_STEP_RESET = 120.0
DEFAULT_STATE = Path("/var/lib/prediction-research/run/kalshi-rate.json")


def min_spacing() -> float:
    try:
        raw = float(os.environ.get("H1_MIN_SPACING", str(MIN_SPACING_DEFAULT)))
    except ValueError:
        return MIN_SPACING_DEFAULT
    return min(2.0, max(0.05, raw))


def _seconds(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except ValueError:
        return default


def h1_priority(now: float, pre: float | None = None, grace: float | None = None) -> bool:
    """True when non-H1 collectors must not call Kalshi."""
    pre = _seconds("PR_H1_PRE_SECONDS", 120.0) if pre is None else pre
    grace = _seconds("PR_H1_GRACE_SECONDS", 20.0) if grace is None else grace
    into = now % QUARTER
    return into >= (QUARTER - pre) or into < grace


def priority_remaining(now: float, pre: float | None = None, grace: float | None = None) -> float:
    pre = _seconds("PR_H1_PRE_SECONDS", 120.0) if pre is None else pre
    grace = _seconds("PR_H1_GRACE_SECONDS", 20.0) if grace is None else grace
    into = now % QUARTER
    if into >= QUARTER - pre:
        return (QUARTER - into) + grace
    if into < grace:
        return grace - into
    return 0.0


def state_path(path: Path | None = None) -> Path:
    if path is not None:
        return Path(path)
    return Path(os.environ.get("PR_RATE_STATE", str(DEFAULT_STATE)))


# During the H1 window, other roles may take at most one slot per second.
# That keeps the 15-minute book polls ahead of H13 without deleting H13's
# scheduled polls (F5 counts them).
PRIORITY_NON_H1_PER_SEC = 1


def _blank() -> dict:
    return {
        "next_ok": 0.0,
        "cooldown": 0.0,
        "requests": 0,
        "http_429": 0,
        "errors": 0,
        "ok": 0,
        "max_cooldown": 0.0,
        "recent": [],
    }


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return _blank()
    if not isinstance(data, dict):
        return _blank()
    base = _blank()
    for key in base:
        if key == "recent" or key not in data:
            continue
        try:
            base[key] = float(data[key]) if key in {"next_ok", "cooldown", "max_cooldown"} else int(data[key])
        except (TypeError, ValueError):
            pass
    recent = data.get("recent")
    if isinstance(recent, list):
        base["recent"] = [item for item in recent if isinstance(item, (list, tuple)) and len(item) >= 2]
    return base


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def _locked(path: Path, fn):
    import fcntl

    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_suffix(path.suffix + ".lock")
    with lock.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            return fn()
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def acquire(role: str, path: Path | None = None, sleep=time.sleep, clock=time.time) -> None:
    """Block until this process may start one Kalshi request.

    Outside the H1 window every role shares the 0.15s spacing. Inside it, H1
    is unlimited apart from that spacing, and every other role is capped at
    one request per second so a collector can still make its scheduled polls.
    """
    path = state_path(path)
    spacing = min_spacing()

    def reserve() -> tuple[float, bool]:
        data = _read(path)
        now = clock()
        recent = []
        for item in data.get("recent") or []:
            try:
                ts = float(item[0])
            except (TypeError, ValueError):
                continue
            if now - ts < 2:
                recent.append([ts, str(item[1])])
        if data["next_ok"] > now + CLOCK_STEP_RESET:
            # Wall clock stepped backwards. Do not stall the recorder for the old stamp.
            data["next_ok"] = now
        if role != "h1" and h1_priority(now):
            recent_others = [item for item in recent if item[1] != "h1" and now - item[0] < 1]
            if len(recent_others) >= PRIORITY_NON_H1_PER_SEC:
                oldest = min(item[0] for item in recent_others)
                data["recent"] = recent
                _write(path, data)
                return max(0.05, 1.0 - (now - oldest)), False
        scheduled = max(now, data["next_ok"])
        data["next_ok"] = scheduled + spacing
        data["requests"] = int(data["requests"]) + 1
        recent.append([scheduled, role])
        data["recent"] = recent
        _write(path, data)
        return max(0.0, scheduled - now), True

    while True:
        try:
            wait, reserved = _locked(path, reserve)
        except OSError as error:
            print(f"[limiter] budget file unavailable ({error}); role={role}", file=sys.stderr, flush=True)
            if role != "h1":
                sleep(spacing)
            return
        if wait > 0:
            sleep(wait)
        if reserved:
            return


def report_429(path: Path | None = None, clock=time.time) -> float:
    """Double the shared cooldown (2s, 4s, ... 30s) and push the next slot out."""
    path = state_path(path)

    def update() -> float:
        data = _read(path)
        cooldown = data["cooldown"] * 2 if data["cooldown"] else COOLDOWN_BASE
        cooldown = min(COOLDOWN_MAX, cooldown)
        now = clock()
        data["cooldown"] = cooldown
        data["next_ok"] = max(data["next_ok"], now + cooldown)
        data["http_429"] = int(data["http_429"]) + 1
        data["max_cooldown"] = max(data["max_cooldown"], cooldown)
        _write(path, data)
        return cooldown

    return _locked(path, update)


def report_ok(path: Path | None = None) -> None:
    """A successful response clears the 429 multiplier. It does not cancel a wait already set."""
    path = state_path(path)

    def update() -> None:
        data = _read(path)
        data["cooldown"] = 0.0
        data["ok"] = int(data["ok"]) + 1
        _write(path, data)

    try:
        _locked(path, update)
    except OSError:
        return


def report_error(path: Path | None = None) -> None:
    path = state_path(path)

    def update() -> None:
        data = _read(path)
        data["errors"] = int(data["errors"]) + 1
        _write(path, data)

    try:
        _locked(path, update)
    except OSError:
        return


def snapshot(path: Path | None = None) -> dict:
    path = state_path(path)
    try:
        data = _read(path) if path.is_file() else _blank()
    except OSError:
        data = _blank()
    data["min_spacing_s"] = min_spacing()
    return data
