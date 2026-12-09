"""Append-only trial ledger.

The committed ledger starts as a header and no data rows. ``append_row`` adds
one row. ``assert_append_only`` rejects any snapshot that modifies or deletes
bytes already in the file.
"""
from __future__ import annotations

import csv
import io
import math
from collections.abc import Mapping
from pathlib import Path

HEADER = (
    "trial_id,date_et,hypothesis,variant,dataset_tag,"
    "n_events,statistic,raw_p,family,prereg_tag,status"
)
COLUMNS = HEADER.split(",")


class LedgerError(ValueError):
    """Raised when a ledger update is not a pure append."""


def append_row(path: str | Path, row: Mapping[str, object]) -> None:
    """Append one row. Raises LedgerError if earlier rows would change."""
    path = Path(path)
    before = path.read_bytes()
    _require_header(before)
    line = _format_row(row)
    write_if_append(path, before + line.encode("utf-8"))


def assert_append_only(before: bytes, after: bytes) -> None:
    """Raise if ``after`` is not ``before`` plus complete new LF rows.

    A shorter file, a changed prefix, or an edit inside the existing bytes is
    a modification or deletion and is refused. An empty addition is allowed.
    """
    if not isinstance(before, bytes) or not isinstance(after, bytes):
        raise TypeError("ledger snapshots must be bytes")
    if not after.startswith(before):
        raise LedgerError("refusing to modify or delete earlier ledger rows")
    added = after[len(before):]
    if added == b"":
        return
    if not before.endswith(b"\n") or b"\r" in before or b"\r" in added:
        raise LedgerError("refusing to modify or delete earlier ledger rows")
    if not added.endswith(b"\n") or b"\n\n" in added:
        raise LedgerError("refusing to modify or delete earlier ledger rows")


def write_if_append(path: str | Path, new_contents: bytes) -> None:
    """Extend ``path`` only when ``new_contents`` is a pure append.

    The file is left unchanged when the proposal modifies or deletes earlier
    rows.
    """
    path = Path(path)
    before = path.read_bytes()
    assert_append_only(before, new_contents)
    suffix = new_contents[len(before):]
    if suffix == b"":
        return
    with path.open("ab") as handle:
        handle.write(suffix)
    if not path.read_bytes().startswith(before):
        raise LedgerError("refusing to modify or delete earlier ledger rows")


def _require_header(raw: bytes) -> None:
    if b"\r" in raw or not raw.endswith(b"\n"):
        raise LedgerError("ledger must be LF-terminated and match the trial header")
    first = raw.split(b"\n", 1)[0]
    if first.decode("ascii") != HEADER:
        raise LedgerError("ledger header does not match the trial ledger")


def _format_row(row: Mapping[str, object]) -> str:
    if not isinstance(row, Mapping):
        raise LedgerError("row must be a mapping of ledger columns")
    missing = [name for name in COLUMNS if name not in row]
    extra = [name for name in row if name not in COLUMNS]
    if missing or extra:
        raise LedgerError("row must contain exactly the ledger columns")
    cells: list[object] = []
    for name in COLUMNS:
        value = row[name]
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise LedgerError(f"{name} must be str, int, or float")
        if isinstance(value, float) and not math.isfinite(value):
            raise LedgerError(f"{name} must be finite")
        if isinstance(value, str) and ("\n" in value or "\r" in value):
            raise LedgerError("ledger cells must not contain line breaks")
        cells.append(value)
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator="\n").writerow(cells)
    line = buffer.getvalue()
    parsed = next(csv.reader(io.StringIO(line)))
    if len(parsed) != len(COLUMNS) or line.count("\n") != 1:
        raise LedgerError("row did not serialize to one ledger record")
    return line
