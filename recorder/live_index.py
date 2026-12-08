"""Clip Kalshi's public crypto live series to one 15-minute window.

`GET /live_data/events/{event}` is unauthenticated. For these markets the
series is the chart Kalshi shows, and the value at maturity matches
`expiration_value`. The payload covers about an hour, so the recorder keeps
the minutes around close instead of appending the whole hour every window.
This is not the raw CF Benchmarks RTI. That feed still needs the WebSocket key.
"""
from __future__ import annotations


def _millis(value) -> float:
    t = float(value)
    return t if t > 1e12 else t * 1000.0


def clip_points(points, close_ts: float, pre: float = 180, post: float = 15) -> list[dict]:
    lo, hi = (close_ts - pre) * 1000.0, (close_ts + post) * 1000.0
    kept = []
    parsed = []
    for point in points or []:
        try:
            t, v = _millis(point["t"]), float(point["v"])
        except (KeyError, TypeError, ValueError):
            continue
        parsed.append({"t": int(t), "v": v})
        if lo <= t <= hi:
            kept.append({"t": int(t), "v": v})
    if kept:
        return kept
    return parsed[-int(pre + post):]


def settlement_gap(points, expiration_value, maturity_ts_ms=None):
    """Last published point minus the official expiration value, when both exist."""
    if expiration_value in (None, "") or not points:
        return None
    try:
        target = float(expiration_value)
    except (TypeError, ValueError):
        return None
    if maturity_ts_ms:
        chosen = min(points, key=lambda point: abs(point["t"] - float(maturity_ts_ms)))
    else:
        chosen = max(points, key=lambda point: point["t"])
    return chosen["v"] - target


def index_record(event: str, coin: str | None, close_time: str | None, close_ts: float, live: dict) -> dict:
    details = live.get("details") if isinstance(live, dict) else None
    details = details if isinstance(details, dict) else {}
    points = clip_points(details.get("timeseries"), close_ts)
    return {
        "kind": "index",
        "event": event,
        "coin": coin or details.get("coin"),
        "close_time": close_time,
        "source": "kalshi_live_data",
        "maturity_ts_ms": details.get("maturity_ts_ms"),
        "points": points,
        "point_count": len(points),
        "last_v": points[-1]["v"] if points else None,
    }
