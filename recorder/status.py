"""Heartbeat file for an always-on H1 recorder.

The JSONL capture can sit quiet for most of a 15-minute window. A process
supervisor needs a separate file that moves while the process is waiting.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

STALE_SECONDS = 180


class Heartbeat:
    def __init__(self, directory: Path) -> None:
        self.path = Path(directory) / "status.json"
        self.started = time.time()
        self._lock = threading.Lock()

    def write(self, **fields) -> None:
        payload = {"pid": os.getpid(), "started": self.started, "updated": time.time(), **fields}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".status.{os.getpid()}.tmp")
        text = json.dumps(payload, separators=(",", ":"))
        with self._lock:
            tmp.write_text(text)
            tmp.replace(self.path)


def status_age(directory: Path, now: float | None = None) -> float:
    data = json.loads((Path(directory) / "status.json").read_text())
    return (time.time() if now is None else now) - float(data["updated"])


def is_fresh(directory: Path, max_age: float = STALE_SECONDS, now: float | None = None) -> bool:
    try:
        return 0 <= status_age(directory, now) <= max_age
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return False
