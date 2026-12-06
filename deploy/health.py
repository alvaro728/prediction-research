"""Check collector freshness and optionally signal a remote dead-man monitor."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import time
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

NS = 1_000_000_000
RECENT_ROWS = 50_000


def read_only(db_path):
    return closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3))


def check(capture, *, transport, max_age, disk_limit, now_ns, backup_marker=None):
    """Return stable health reasons and measurements without mutating capture state."""
    failures, metrics = [], {}

    def freshness(name, stamp):
        if not isinstance(stamp, int):
            failures.append(f"{name}_missing")
            return
        age = (now_ns - stamp) / NS
        metrics[f"{name}_age_seconds"] = round(age, 2)
        if age < -5:
            failures.append(f"{name}_timestamp_in_future")
        elif age > max_age:
            failures.append(f"{name}_stale")

    if not capture.is_dir():
        return ["capture_directory_missing"], metrics
    usage = shutil.disk_usage(capture)
    consumed = 100 * usage.used / usage.total
    metrics["disk_used_pct"] = round(consumed, 2)
    if consumed >= disk_limit:
        failures.append("disk_limit_reached")

    source = "kalshi_ws" if transport == "ws" else "kalshi_rest"
    try:
        with read_only(capture / "capture.sqlite") as db:
            # Bound the scan even when a damaged or quiet stream has never produced a book.
            book, trade, disconnect = db.execute("""
                SELECT
                    max(CASE WHEN json_extract(record, '$.kind') IN ('book', 'book_delta')
                                  AND json_extract(record, '$.source') = ?
                             THEN json_extract(record, '$.received_at_ns') END),
                    max(CASE WHEN json_extract(record, '$.kind') = 'trade_coverage'
                             THEN json_extract(record, '$.received_at_ns') END),
                    max(CASE WHEN json_extract(record, '$.kind') IN ('ws_gap', 'ws_disconnected')
                             THEN json_extract(record, '$.received_at_ns') END)
                FROM events
                WHERE id > (SELECT coalesce(max(id), 0) FROM events) - ?
            """, (source, RECENT_ROWS)).fetchone()
            latest = db.execute("""
                SELECT p.dataset_version, json_extract(e.record, '$.received_at_ns')
                FROM published_segments p JOIN events e ON e.id = p.last_id
                ORDER BY p.first_id DESC LIMIT 1
            """).fetchone()
        freshness("book", book)
        freshness("trade_reconciliation", trade)
        if transport == "ws" and disconnect is not None and (book is None or disconnect >= book):
            failures.append("websocket_waiting_for_recovery")
        freshness("published_data", latest[1] if latest else None)
        if latest and not (capture / "parquet" / latest[0] / "manifest.json").is_file():
            failures.append("published_manifest_missing")
    except sqlite3.Error as error:
        metrics["journal_error"] = type(error).__name__
        failures.append("journal_unreadable")

    if backup_marker is not None:
        if not backup_marker.is_file():
            failures.append("backup_missing")
        else:
            age = (now_ns - backup_marker.stat().st_mtime_ns) / NS
            metrics["backup_age_seconds"] = round(age, 2)
            if age < -5 or age > 30 * 3600:
                failures.append("backup_stale_or_clock_error")
    return failures, metrics


def heartbeat(url, healthy, send=urlopen):
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
            or not parts.path.strip("/") or parts.query or parts.fragment):
        raise ValueError("heartbeat requires an HTTPS ping URL with a path and no query")
    target = url.rstrip("/") + ("" if healthy else "/fail")
    with send(target, timeout=5) as response:
        if response.status != 200 or response.read(32).strip() != b"OK":
            raise ValueError("heartbeat endpoint did not acknowledge the ping")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--transport", choices=("rest", "ws"), required=True)
    parser.add_argument("--max-age", type=int, default=180)
    parser.add_argument("--disk-limit", type=int, default=80, help="fail at this percentage used")
    parser.add_argument("--unit", help="also check this systemd service is active")
    parser.add_argument("--backup-marker", type=Path)
    args = parser.parse_args()
    if args.max_age <= 0 or not 1 <= args.disk_limit <= 100:
        parser.error("invalid health thresholds")
    failures, metrics = check(args.capture, transport=args.transport, max_age=args.max_age,
                              disk_limit=args.disk_limit, now_ns=time.time_ns(), backup_marker=args.backup_marker)
    if args.unit:
        try:
            active = subprocess.run(["/usr/bin/systemctl", "is-active", "--quiet", args.unit],
                                    timeout=5, check=False).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            active = False
        if not active:
            failures.append("collector_service_inactive")
    directory = os.environ.get("CREDENTIALS_DIRECTORY")
    if directory:
        credential = Path(directory) / "health-ping-url"
        if credential.is_file():
            try:
                heartbeat(credential.read_text().strip(), not failures)
            except (OSError, URLError, ValueError):
                # Exceptions from HTTP clients may include the secret URL.
                failures.append("external_heartbeat_failed")
    print(json.dumps({"healthy": not failures, "failures": failures, **metrics}, sort_keys=True), flush=True)
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
