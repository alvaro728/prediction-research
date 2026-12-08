"""Read recorder JSONL while retaining the original bytes of invalid lines."""

import gzip
import json
import math
from pathlib import Path

REQUIRED_FIELDS = {
    "market": ("ticker",),
    "book": ("ticker", "yes", "no"),
    "book_gap": ("ticker", "scheduled_ts", "reason"),
    "spot": ("coin", "t"),
    "spot_gap": ("coins", "from_slot", "until_slot"),
    "result": ("ticker",),
    "settlement_incomplete": ("ticker", "reason"),
    "ws": ("m", "recv_ts"),
    "index": ("event", "points"),
    "index_gap": ("reason",),
}


def decode_record(raw: bytes) -> dict:
    record = json.loads(raw)
    if not isinstance(record, dict) or not isinstance(record.get("kind"), str):
        raise ValueError("expected an object with a kind")
    kind = record["kind"]
    if any(key not in record for key in REQUIRED_FIELDS.get(kind, ())):
        raise ValueError("missing recorder fields")
    if kind == "book" and "recv_ts" not in record and "received_at_ns" not in record:
        raise ValueError("missing book receipt time")
    for key in ("recv_ts", "scheduled_ts", "book_start_ts", "book_close_ts", "request_started_ts", "request_seconds"):
        if key in record and (not isinstance(record[key], (float, int)) or not math.isfinite(record[key])):
            raise ValueError(f"invalid {key}")
    if kind == "book" and not all(isinstance(record[side], list) for side in ("yes", "no")):
        raise ValueError("expected bid level lists")
    return record


def paths_for(path: Path) -> list[Path]:
    return sorted(p for p in path.iterdir() if p.name.endswith((".jsonl", ".jsonl.gz"))) if path.is_dir() else [path]


def read_records(paths, on_invalid=None):
    for path in paths:
        path = Path(path)
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rb") as stream:
            for number, raw in enumerate(stream, 1):
                if not raw.strip():
                    continue
                try:
                    record = decode_record(raw)
                except (ValueError, UnicodeError):
                    if on_invalid is not None:
                        on_invalid(path, number, raw)
                    continue
                yield record
