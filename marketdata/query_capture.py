"""Use DuckDB to query the collector's finalized Parquet segments."""

import argparse
from pathlib import Path
import sqlite3

import duckdb

from marketdata.schema import TABLES


def open_capture(root: Path):
    """Expose only versions referenced by the durable publication catalog."""
    uri = (root / "capture.sqlite").resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as state:
        versions = [name for (name,) in state.execute(
            "SELECT dataset_version FROM published_segments ORDER BY first_id"
        )]
    if not versions:
        raise ValueError("no published segments")
    db = duckdb.connect()
    try:
        for table in TABLES:
            files = [str(root / "parquet" / version / f"{table}.parquet") for version in versions]
            db.read_parquet(files, union_by_name=True).create_view(table)
    except BaseException:
        db.close()
        raise
    return db


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--sql", required=True, type=Path)
    args = parser.parse_args()
    with open_capture(args.capture) as db:
        for statement in db.extract_statements(args.sql.read_text()):
            result = db.execute(statement)
            print(tuple(col[0] for col in result.description))
            for row in result.fetchall():
                print(row)


if __name__ == "__main__":
    main()
