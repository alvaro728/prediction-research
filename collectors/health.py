"""Host health report: last-write age, H13 week coverage, clock, disk.

Writes one JSON document. Exits 0 when nothing is flagged and 1 when a
collector is stale, H13 coverage is under 95% after enough slots, an H13
gap exceeds 30 minutes, or the last clock check failed. The scanner is
on-demand; a disabled unit is not a fault.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from collectors.h13 import FAULT_SECONDS, coverage_report, read_heartbeats

NY = ZoneInfo("America/New_York")


def _age(path: Path) -> float | None:
    if not path.exists():
        return None
    return time.time() - path.stat().st_mtime


def _newest(paths: list[Path]) -> Path | None:
    found = [path for path in paths if path.is_file()]
    if not found:
        return None
    return max(found, key=lambda path: path.stat().st_mtime)


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return None


def _installed(path: Path):
    try:
        return datetime.fromtimestamp(float(path.read_text().strip()), timezone.utc)
    except (OSError, ValueError):
        return None


def _scanner_enabled() -> bool | None:
    systemctl = os.environ.get("SYSTEMCTL", "/usr/bin/systemctl")
    if not Path(systemctl).is_file() and systemctl == "/usr/bin/systemctl":
        return None
    import subprocess
    try:
        result = subprocess.run([systemctl, "is-enabled", "--quiet", "pr-scanner-watch.service"],
                                timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        return False
    return None


def _clock(path: Path) -> dict:
    if not path.is_file():
        return {"ok": None, "age_s": None, "offset_ms": None}
    last = None
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                last = line
    except OSError:
        return {"ok": False, "age_s": _age(path), "offset_ms": None, "error": "unreadable"}
    if not last:
        return {"ok": None, "age_s": _age(path), "offset_ms": None}
    try:
        row = json.loads(last)
    except json.JSONDecodeError:
        return {"ok": False, "age_s": _age(path), "offset_ms": None, "error": "bad json"}
    return {
        "ok": bool(row.get("ok")),
        "age_s": None if _age(path) is None else round(_age(path), 1),
        "offset_ms": row.get("offset_ms"),
        "leap": row.get("leap"),
    }


def build_report(data: Path, *, now: float | None = None, scanner_enabled: bool | None = None) -> dict:
    now = time.time() if now is None else now
    moment = datetime.fromtimestamp(now, timezone.utc)
    faults: list[str] = []

    h1_dir = data / "h1"
    h1_files = list(h1_dir.glob("*.rest.jsonl")) + list(h1_dir.glob("*.rest.jsonl.gz"))
    h1_status = h1_dir / "status.json"
    h1_newest = _newest(h1_files + ([h1_status] if h1_status.is_file() else []))
    h1_age = None if h1_newest is None else now - h1_newest.stat().st_mtime
    h1 = {
        "last_write_age_s": None if h1_age is None else round(h1_age, 1),
        "last_path": None if h1_newest is None else str(h1_newest),
        "stale": h1_age is None or h1_age > 180,
    }
    if h1["stale"]:
        faults.append("h1_stale" if h1_age is not None else "h1_no_data")

    h13_dir = data / "h13"
    alive = h13_dir / "alive.json"
    alive_age = None if not alive.is_file() else now - alive.stat().st_mtime
    h13_stale = alive_age is None or alive_age > 90
    heartbeats = read_heartbeats(h13_dir / "heartbeat.jsonl")
    coverage = coverage_report(heartbeats, moment, installed_at=_installed(h13_dir / "installed_at"))
    for series, row in coverage["series"].items():
        if row["fault_over_30min"]:
            faults.append(f"h13_{series}_gap_over_30min")
        if row["below_target"]:
            faults.append(f"h13_{series}_coverage_below_95")
    if h13_stale:
        faults.append("h13_stale" if alive_age is not None else "h13_no_heartbeat")
    h13 = {
        "last_write_age_s": None if alive_age is None else round(alive_age, 1),
        "stale": h13_stale,
        "fault_threshold_s": FAULT_SECONDS,
    }

    if scanner_enabled is None:
        scanner_enabled = _scanner_enabled()
    scan_dir = data / "scanner"
    scan_files = list(scan_dir.glob("flags/*.jsonl")) + list(scan_dir.glob("snapshots/*/*"))
    scan_newest = _newest(scan_files)
    scan_age = None if scan_newest is None else now - scan_newest.stat().st_mtime
    scanner = {
        "enabled": scanner_enabled,
        "last_write_age_s": None if scan_age is None else round(scan_age, 1),
        "last_path": None if scan_newest is None else str(scan_newest),
    }
    if scanner_enabled and (scan_age is None or scan_age > 3 * 3600):
        faults.append("scanner_stale" if scan_age is not None else "scanner_no_output")
        scanner["stale"] = True
    else:
        scanner["stale"] = False

    clock = _clock(data / "logs" / "clock.jsonl")
    if clock.get("ok") is None and clock.get("age_s") is None:
        faults.append("clock_missing")
    elif clock.get("ok") is False:
        faults.append("clock_offset")
    if clock.get("age_s") is not None and clock["age_s"] > 15 * 60:
        faults.append("clock_check_stale")
        clock["stale"] = True
    else:
        clock["stale"] = False

    usage = shutil.disk_usage(data if data.is_dir() else data.parent if data.parent.exists() else Path("/"))
    try:
        data_bytes = sum(path.stat().st_size for path in data.rglob("*") if path.is_file()) if data.is_dir() else 0
    except OSError:
        data_bytes = None

    return {
        "generated_at_utc": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generated_at_et": moment.astimezone(NY).isoformat(timespec="seconds"),
        "ok": not faults,
        "faults": faults,
        "collectors": {"h1": h1, "h13": h13, "scanner": scanner},
        "h13_coverage": coverage,
        "clock": clock,
        "disk": {
            "data_bytes": data_bytes,
            "volume_used_pct": round(100 * usage.used / usage.total, 2),
            "volume_free_bytes": usage.free,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path(os.environ.get("DATA_DIR", "/var/lib/prediction-research/data")))
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    report = build_report(args.data)
    out = args.out or (args.data / "health" / "status.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, out)
    print(json.dumps({"ok": report["ok"], "faults": report["faults"], "path": str(out)}, sort_keys=True), flush=True)
    raise SystemExit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
