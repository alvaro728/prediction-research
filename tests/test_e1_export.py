import gzip
import json
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from marketdata.export_e1 import export, sha256

TICKER = "KXBTC15M-test"
COINBASE_TS = "2026-12-06T20:28:00.521141527Z"


def capture(lines, path):
    contents = b"".join(
        row if isinstance(row, bytes) else (json.dumps(row) + "\n").encode() for row in lines
    )
    path.write_bytes(gzip.compress(contents, mtime=0) if path.suffix == ".gz" else contents)
    return contents


def table(con, dataset, name):
    con.read_parquet(str(dataset / f"{name}.parquet")).create_view(name)


def market():
    return {"kind": "market", "ticker": TICKER, "run_id": "r", "recv_ts": 99,
            "book_start_ts": 100, "close_time": "1970-01-01T00:01:43Z",
            "expected_book_slots": 3, "rules_primary": "settles against BRTI"}


def book(scheduled=100, received=100.125):
    return {"kind": "book", "ticker": TICKER, "run_id": "r",
            "scheduled_ts": scheduled, "recv_ts": received,
            "yes": [["0.333333333333333333", "0.123456789012345678"]],
            "no": [], "raw": {"orderbook_fp": {"no_dollars": [], "yes_dollars": []}}}


def test_reconciles_every_physical_line_and_preserves_exact_values(tmp_path):
    source = tmp_path / "capture.jsonl.gz"
    original = capture([
        market(), book(), book(), b'{"kind":"book"}\n', b'\n', b'{"kind":"ws","m":{},"recv_ts":100}\n',
        {"kind": "settlement_pending", "ticker": TICKER, "run_id": "r", "recv_ts": 104},
        {"kind": "result", "ticker": TICKER, "run_id": "r", "recv_ts": 106, "result": "no",
         "index_id": "BRTI", "expiration_value": "46627.68", "complete": True,
         "settlement_ts": "1970-01-01T00:01:44.177792123Z"},
        b'{"kind": "truncated"',
    ], source)
    dataset = export(source, tmp_path / "exports")
    manifest = json.loads((dataset / "manifest.json").read_text())

    assert manifest["identity"]["inputs"][0]["sha256"] == sha256(source.read_bytes())
    assert manifest["identity"]["inputs"][0]["decoded_sha256"] == sha256(original)
    assert manifest["coverage"]["raw_dispositions"] == {
        "accepted": 4, "duplicate": 1, "invalid": 2, "blank": 1, "unsupported": 1,
    }
    assert manifest["coverage"]["windows"][0]["missing_book_slots"] == 2
    assert manifest["coverage"]["windows"][0]["complete_settlement_seen"] is True
    for entry in manifest["tables"].values():
        assert entry["sha256"] == sha256((dataset / entry["path"]).read_bytes())

    with duckdb.connect() as con:
        for name in manifest["tables"]:
            table(con, dataset, name)
            assert con.execute(f"SELECT count(*) FROM {name}").fetchone()[0] == manifest["tables"][name]["rows"]
        rows = con.execute("SELECT raw_bytes FROM raw_records ORDER BY line_number").fetchall()
        assert b"".join(raw for (raw,) in rows) == original
        duplicate_id = con.execute("SELECT duplicate_of FROM raw_records WHERE disposition='duplicate'").fetchone()[0]
        assert duplicate_id == con.execute("SELECT raw_id FROM raw_records WHERE line_number=2").fetchone()[0]
        price, quantity = con.execute(
            "SELECT levels[1].price, levels[1].quantity FROM book_events"
        ).fetchone()
        assert price == Decimal("0.333333333333333333")
        assert quantity == Decimal("0.123456789012345678")
        assert con.execute("SELECT official_value, finalized_at_ns FROM settlements WHERE complete").fetchone() == (
            Decimal("46627.68"), 104_177_792_123,
        )


def test_spot_timestamps_missing_fields_and_late_receipt_are_independent(tmp_path):
    source = tmp_path / "capture.jsonl"
    capture([
        market(), book(101, 102.5), book(100, 100.2), book(102, 104), book(102, 101.9),
        {"kind": "spot", "coin": "BTC", "run_id": "r", "t": 100, "recv_ts": 100.5,
         "coinbase": "123.000000000000000002", "kraken": None, "proxy": "123.000000000000000002",
         "sources": {"coinbase": {"recv_ts": 100.25, "source_ts": COINBASE_TS, "source_ts_kind": "last_trade"},
                     "kraken": {"reason": "timeout"}}},
    ], source)
    dataset = export(source, tmp_path / "exports")
    manifest = json.loads((dataset / "manifest.json").read_text())
    win = manifest["coverage"]["windows"][0]
    assert (win["book_rows"], win["covered_book_slots"], win["missing_book_slots"]) == (4, 2, 1)
    with duckdb.connect() as con:
        table(con, dataset, "observations")
        table(con, dataset, "external_observations")
        assert con.execute("SELECT count(*) FROM observations WHERE list_contains(quality_flags, 'late_sample')").fetchone() == (2,)
        assert con.execute("SELECT count(*) FROM observations WHERE list_contains(quality_flags, 'receipt_order_regression')").fetchone() == (2,)
        assert con.execute("SELECT count(*) FROM observations WHERE list_contains(quality_flags, 'receipt_before_schedule')").fetchone() == (1,)
        providers = {row[0]: row[1:] for row in con.execute(
            """SELECT provider_id, received_at_ns, source_ts_ns, quality_flags, value
               FROM observations JOIN external_observations USING (observation_id)"""
        ).fetchall()}
        assert providers["coinbase"] == (
            100_250_000_000, 1_796_588_880_521_141_527, [], Decimal("123.000000000000000002"),
        )
        assert providers["kraken"] == (None, None, ["missing_source_time", "missing_receipt_time", "timeout"], None)
        assert providers["prediction_research"][0] == 100_500_000_000
        assert "derived_proxy" in providers["prediction_research"][2]


def test_repeat_export_is_idempotent_and_refuses_corrupted_files(tmp_path):
    source = tmp_path / "capture.jsonl"
    capture([book()], source)
    out = tmp_path / "exports"
    result = export(source, out)
    original = {file.name: file.read_bytes() for file in result.iterdir()}
    assert export(source, out) == result
    second_root = export(source, tmp_path / "other")
    assert second_root.name == result.name
    assert {file.name: file.read_bytes() for file in second_root.iterdir()} == original

    (result / "book_events.parquet").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum mismatch"):
        export(source, out)
    assert (result / "book_events.parquet").read_bytes() == b"corrupt"


def test_invalid_schema_and_out_of_scale_numbers_stay_in_raw_archive(tmp_path):
    source = tmp_path / "capture.jsonl"
    bad_number = book()
    bad_number["yes"][0][0] = "0.0000000000000000001"
    bad_type = market()
    bad_type["expected_book_slots"] = "three"
    capture([bad_number, bad_type, book()], source)
    dataset = export(source, tmp_path / "exports")
    with duckdb.connect() as con:
        table(con, dataset, "raw_records")
        assert con.execute(
            "SELECT disposition, reason FROM raw_records ORDER BY line_number"
        ).fetchall() == [
            ("invalid", "number would lose precision at scale 18"),
            ("invalid", "invalid type for instrument_versions.expected_book_slots"),
            ("accepted", None),
        ]


def test_documented_queries_run_against_fixture(tmp_path):
    source = tmp_path / "capture.jsonl"
    capture([market(), book()], source)
    result = export(source, tmp_path / "exports")
    with duckdb.connect() as con:
        for name in json.loads((result / "manifest.json").read_text())["tables"]:
            table(con, result, name)
        sql_file = Path(__file__).resolve().parents[1] / "docs/e1-parquet.sql"
        results = [con.execute(query).fetchall() for query in con.extract_statements(sql_file.read_text())]
        assert results[0] == [("accepted", 2)]
        assert results[1] == [(f"kalshi:{TICKER}", 3, 1)]
