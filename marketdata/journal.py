"""Durable single-writer capture journal and immutable segment publisher."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

from marketdata.export_e1 import export

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, record TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS checkpoints (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS trades (ticker TEXT, trade_id TEXT, signature TEXT,
    PRIMARY KEY (ticker, trade_id));
CREATE TABLE IF NOT EXISTS watched (ticker TEXT PRIMARY KEY, metadata TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS trade_cursors (ticker TEXT PRIMARY KEY, through_ts INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS published_segments (
    first_id INTEGER PRIMARY KEY, last_id INTEGER NOT NULL, dataset_version TEXT NOT NULL
);
"""


@contextmanager
def open_journal(root):
    root.mkdir(parents=True, exist_ok=True)
    with (root / "collector.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("another collector owns this output directory") from error
        db = sqlite3.connect(root / "capture.sqlite")
        try:
            db.executescript(SCHEMA)
            yield Journal(root, db)
        finally:
            db.close()


class Journal:
    def __init__(self, root, db):
        self.root, self.db = root, db
        self.run_id = uuid4().hex
        self.next_id = db.execute("SELECT coalesce(max(id), 0) + 1 FROM events").fetchone()[0]
        self.data_count = 0

    def append(self, record, receipt=None):
        record = {
            **record, "received_at_ns": time.time_ns() if receipt is None else receipt,
            "run_id": self.run_id, "ingest_ordinal": self.next_id, "capture_format": "kalshi_collector",
        }
        self.db.execute("INSERT INTO events VALUES (?, ?)",
                        (self.next_id, json.dumps(record, separators=(",", ":"), default=str, allow_nan=False)))
        self.next_id += 1
        if record["kind"] in {"market", "book", "book_delta", "trade", "result"}:
            self.data_count += 1

    def trade(self, record, receipt):
        raw = record["raw"]
        trade_id = raw["trade_id"]
        if not isinstance(trade_id, str) or not trade_id:
            raise ValueError("missing native trade id")
        # Source time and field names can differ between REST and WebSocket copies.
        signature = json.dumps([record.get(key) for key in ("yes_price", "no_price", "quantity", "taker_side")],
                               default=str)
        key = (record["ticker"], trade_id)
        prior = self.db.execute("SELECT signature FROM trades WHERE ticker=? AND trade_id=?", key).fetchone()
        if prior is None:
            self.append(record, receipt)
            self.db.execute("INSERT INTO trades VALUES (?, ?, ?)", (*key, signature))
            return "accepted"
        if signature != prior[0]:
            self.append({**record, "kind": "trade_conflict", "reason": "native_trade_id_conflict"}, receipt)
            return "conflict"
        return "duplicate"

    def remember(self, metadata):
        self.db.execute("INSERT OR REPLACE INTO watched VALUES (?, ?)",
                        (metadata["ticker"], json.dumps(metadata, default=str)))

    def cursor(self, ticker, first):
        self.db.execute("INSERT OR IGNORE INTO trade_cursors VALUES (?, ?)", (ticker, first))
        return self.db.execute("SELECT through_ts FROM trade_cursors WHERE ticker=?", (ticker,)).fetchone()[0]

    def checkpoint(self, name, default=0):
        row = self.db.execute("SELECT value FROM checkpoints WHERE name=?", (name,)).fetchone()
        return row[0] if row else default

    def segment(self, limit=10_000):
        """Freeze a bounded row range in SQLite before publishing either file."""
        self.db.commit()
        first = self.checkpoint("published") + 1
        last = self.checkpoint("sealed")
        if last < first:
            last = min(self.next_id - 1, first + limit - 1)
            if last < first:
                return None
            self.db.execute("INSERT OR REPLACE INTO checkpoints VALUES ('sealed', ?)", (last,))
            self.db.commit()
        records = self.db.execute("SELECT record FROM events WHERE id BETWEEN ? AND ? ORDER BY id", (first, last))
        return first, last, "".join(value + "\n" for (value,) in records).encode()

    def published(self, last, dataset):
        first = self.checkpoint("published") + 1
        self.db.execute("INSERT INTO published_segments VALUES (?, ?, ?)", (first, last, dataset.name))
        self.db.execute("INSERT OR REPLACE INTO checkpoints VALUES ('published', ?)", (last,))
        self.db.commit()


def publish(root: Path, segment):
    first, last, data = segment
    raw = root / "raw" / f"{first:016d}-{last:016d}.jsonl"
    raw.parent.mkdir(exist_ok=True)
    if raw.exists():
        if raw.read_bytes() != data:
            raise ValueError(f"sealed raw file differs from journal: {raw.name}")
    else:
        staging = raw.with_suffix(".partial")
        with staging.open("wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        staging.replace(raw)
    dataset = export(raw, root / "parquet")
    # The checkpoint may advance only after raw and manifest files are durable.
    for path in (raw, *dataset.iterdir(), raw.parent, dataset, dataset.parent, root):
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    return dataset
