"""Export sealed Kalshi collector or E1 JSONL to a versioned Parquet dataset."""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import io
import json
import re
import tempfile
from collections import Counter
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

import polars as pl

from marketdata import schema
from recorder import records
from recorder.record_15m import KRAKEN, KRAKEN_KEYS

DATASET = "kalshi_market_data"
VENUE = "kalshi"
PROXY = "prediction_research"
SETTLEMENT_KINDS = {"result", "settlement_pending", "settlement_error", "settlement_incomplete"}
CONTROL_KINDS = {"run_start", "run_end", "book_gap", "spot_gap", "discovery_gap",
                 "discovery_error", "record_quarantined", "trade_gap", "trade_coverage",
                 "trade_conflict", "selection_changed", "ws_connected", "ws_disconnected",
                 "ws_gap", "ws_duplicate", "ws_ack", "ws_rejected", "subscription_ack",
                 "index", "index_gap"}
ISO_TIME = re.compile(r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})")
SECOND = 1_000_000_000
INT_MAX = (1 << 63) - 1


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def epoch_ns(value, scale: int = SECOND) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("invalid epoch time")
    with localcontext() as context:
        context.prec = 50
        scaled = Decimal(value) * scale
    if not scaled.is_finite() or scaled != scaled.to_integral_value() or not -INT_MAX - 1 <= scaled <= INT_MAX:
        raise ValueError("timestamp is outside the exact nanosecond range")
    return int(scaled)


def iso_ns(value: str | None) -> int | None:
    if value is None or value == "":
        return None
    match = ISO_TIME.fullmatch(value)
    if not match:
        raise ValueError("timestamp requires an explicit timezone and up to nine fractional digits")
    whole, fraction, zone = match.groups()
    stamp = dt.datetime.fromisoformat(whole + zone)
    seconds = (stamp - dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)) // dt.timedelta(seconds=1)
    return epoch_ns(seconds * SECOND + int((fraction or "").ljust(9, "0")), scale=1)


def exact(value) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("invalid numerical value")
    number = Decimal(value)
    if not number.is_finite() or (number and number.adjusted() >= 20):
        raise ValueError("number outside DECIMAL(38,18)")
    with localcontext() as context:
        context.prec = 38
        fixed = number.quantize(Decimal("1e-18"))
    if fixed != number:
        raise ValueError("number would lose precision at scale 18")
    return fixed


def reject_constant(value):
    raise ValueError(f"non-finite JSON constant {value}")


def source_time(raw, *, iso_field, millis_field=None, kind):
    if millis_field and raw.get(millis_field) is not None:
        return epoch_ns(raw[millis_field], scale=1_000_000), kind
    value = raw.get(iso_field)
    if isinstance(value, str) and ISO_TIME.fullmatch(value):
        return iso_ns(value), kind
    if millis_field and isinstance(value, (Decimal, int)) and not isinstance(value, bool):
        return epoch_ns(value), kind
    return None, None


def envelope(record, raw_id, ordinal, kind, *, provider=VENUE, venue=VENUE, instrument=None,
             source=(None, None), receipt=None, reason=None):
    native = instrument if instrument is not None else record.get("ticker")
    scheduled = epoch_ns(record.get("scheduled_ts", record.get("t")))
    flags = []
    if source[0] is None:
        flags.append("missing_source_time")
    if receipt is None:
        flags.append("missing_receipt_time")
    if scheduled is not None and receipt is not None:
        if receipt < scheduled:
            flags.append("receipt_before_schedule")
        elif receipt >= scheduled + SECOND:
            flags.append("late_sample")
    if reason:
        if not isinstance(reason, str):
            raise ValueError("invalid quality reason")
        flags.append(reason)
    live = record.get("capture_format") == "kalshi_collector"
    raw = record.get("raw") or {}
    msg = raw.get("msg") or {}
    return {
        "observation_id": f"{raw_id}:{provider}", "raw_id": raw_id, "observation_type": kind,
        "provider_id": provider, "dataset_id": DATASET if live else "e1_kalshi_rest", "venue_id": venue,
        "instrument_id": f"{venue or provider}:{native}" if native else None, "native_instrument_id": native,
        "capture_run_id": record.get("run_id"), "ingest_ordinal": record.get("ingest_ordinal", ordinal),
        "connection_id": record.get("connection_id"), "source_seq": record.get("seq"),
        "subscription_id": str(record["sid"]) if record.get("sid") is not None else None,
        "source_clock": str(msg["clock"]) if "clock" in msg else None,
        "published_at_ns": epoch_ns(record.get("sending_ts_ms", raw.get("sending_ts_ms")), scale=1_000_000),
        "source_ts_ns": source[0], "source_ts_kind": source[1],
        "received_at_ns": receipt, "scheduled_at_ns": scheduled,
        "schema_version": schema.SCHEMA_VERSION, "quality_flags": flags,
    }


def spot_rows(record, raw_id, ordinal):
    coin = record["coin"]
    for name in ("coinbase", "kraken", "proxy"):
        details = record.get("sources", {}).get(name, {})
        raw = details.get("raw") or {}
        if name == "proxy":
            receipt = receipt_time(record)
            source = (None, None)
            provider, venue, native = PROXY, None, f"{coin}-USD"
        else:
            receipt = epoch_ns(details.get("recv_ts"))
            source = (iso_ns(details.get("source_ts")), details.get("source_ts_kind"))
            provider, venue = name, name
            native = KRAKEN.get(coin, f"{coin}USD") if name == "kraken" else f"{coin}-USD"
        value = exact(record.get(name))
        reason = details.get("reason") or ("missing_value" if value is None else None)
        obs = envelope(record, raw_id, ordinal, "spot_proxy" if name == "proxy" else "spot_mid",
                       provider=provider, venue=venue, instrument=native, source=source, receipt=receipt, reason=reason)
        if name == "proxy":
            obs["quality_flags"].append("derived_proxy")
        elif not details:
            obs["quality_flags"].append("missing_source_details")
        bid = ask = None
        if name == "coinbase" and isinstance(raw, dict) and value is not None:
            bid, ask = exact(raw.get("bid")), exact(raw.get("ask"))
        if name == "kraken" and isinstance(raw, dict) and value is not None:
            quotes = raw.get("result") or {}
            # E1 may poll several coins in one request. Match this row to its own quote.
            aliases = KRAKEN_KEYS.get(coin, (native,))
            quote = next((quotes[key] for key in aliases if key in quotes), {})
            bid = exact(quote["b"][0]) if quote.get("b") else None
            ask = exact(quote["a"][0]) if quote.get("a") else None
        yield obs, "external_observations", {
            "metric": "mid_price", "units": "USD",
            "value": value, "bid": bid, "ask": ask,
        }


def receipt_time(record):
    if record.get("received_at_ns") is not None:
        return epoch_ns(record["received_at_ns"], scale=1)
    # The epoch field is more precise than the ISO rendering emitted by E1.
    if record.get("recv_ts") is not None:
        return epoch_ns(record["recv_ts"])
    return iso_ns(record.get("recv_utc"))


def normalize(record, raw_id, ordinal):
    kind = record["kind"]
    native_raw = record.get("raw") or {}
    receipt = receipt_time(record)
    if kind == "spot":
        return list(spot_rows(record, raw_id, ordinal))
    if kind == "market":
        source = source_time(native_raw, iso_field="updated_time", kind="market_updated")
        obs = envelope(record, raw_id, ordinal, "instrument_version", source=source, receipt=receipt)
        return [(obs, "instrument_versions", {
            "venue_event_id": record.get("event_ticker"), "status": native_raw.get("status"),
            "open_at_ns": iso_ns(record.get("open_time")), "close_at_ns": iso_ns(record.get("close_time")),
            "book_start_at_ns": epoch_ns(record.get("book_start_ts")),
            "expected_book_slots": record.get("expected_book_slots"),
            "rules_primary": record.get("rules_primary"), "rules_secondary": native_raw.get("rules_secondary"),
            "benchmark_id": (record.get("benchmark") or {}).get("index_id"),
            "strike_type": record.get("strike_type"), "floor_strike": exact(record.get("floor_strike")),
            "price_grid": record.get("price_level_structure"),
            "volume": exact(native_raw.get("volume_fp")), "volume_24h": exact(native_raw.get("volume_24h_fp")),
            "open_interest": exact(native_raw.get("open_interest_fp")),
        })]
    if kind in {"book", "book_delta"}:
        book_raw = native_raw.get("msg") or native_raw.get("orderbook_fp") or {}
        clock = native_raw if "ts_ms" in native_raw or "ts" in native_raw else book_raw
        source = source_time(clock, iso_field="ts", millis_field="ts_ms", kind="book_event")
        delta = kind == "book_delta"
        obs = envelope(record, raw_id, ordinal, kind if delta else "book_snapshot", source=source, receipt=receipt)
        top = {key: exact(record.get(key)) for key in ("best_yes_bid", "best_yes_ask", "yes_bid_size", "yes_ask_size")}
        bid, ask = top["best_yes_bid"], top["best_yes_ask"]
        if bid is not None and ask is not None and bid >= ask:
            obs["quality_flags"].append("crossed_or_locked_book")
        if delta:
            return [(obs, "book_events", {
                "event_type": "delta", "levels": [{"outcome_id": record["side"], "side": "bid",
                                                 "price": exact(record["price"]), "quantity": exact(record["change"])}],
                "size_after": exact(record["size_after"]), **top,
            })]
        if not record["yes"] and not record["no"]:
            obs["quality_flags"].append("empty_book")
        elif not record["yes"] or not record["no"]:
            obs["quality_flags"].append("one_sided_book")
        levels = []
        for outcome in ("yes", "no"):
            for level in record[outcome]:
                price, quantity = exact(level[0]), exact(level[1])
                if price is None or quantity is None or not 0 <= price <= 1 or quantity < 0:
                    raise ValueError("invalid price or quantity in book level")
                levels.append({"outcome_id": outcome, "side": "bid", "price": price, "quantity": quantity})
        return [(obs, "book_events", {"event_type": "snapshot", "requested_depth": record.get("depth"),
                                      "levels": levels, **top})]
    if kind == "trade":
        clock = source_time(native_raw, iso_field="ts", millis_field="ts_ms", kind="trade")
        if clock[0] is None and native_raw.get("created_time"):
            clock = iso_ns(native_raw["created_time"]), "trade"
        obs = envelope(record, raw_id, ordinal, kind, source=clock, receipt=receipt)
        obs["native_event_id"] = native_raw["trade_id"]
        return [(obs, "trades", {
            "trade_id": native_raw["trade_id"], "yes_price": exact(record["yes_price"]),
            "no_price": exact(record["no_price"]), "quantity": exact(record["quantity"]),
            "taker_side": record.get("taker_side"), "is_block_trade": native_raw.get("is_block_trade"),
        })]
    if kind in SETTLEMENT_KINDS:
        inner = native_raw.get("market") or {}
        finalized = iso_ns(record.get("settlement_ts"))
        source = (finalized, "settlement_finalized") if finalized is not None else (None, None)
        obs = envelope(record, raw_id, ordinal, kind, source=source, receipt=receipt, reason=record.get("reason"))
        outcome = record.get("result") or None
        official_value = exact(record.get("expiration_value"))
        payout = exact(inner.get("settlement_value_dollars"))
        if record.get("capture_format") == "kalshi_collector":
            complete = record.get("complete") is True
        else:
            complete = outcome in {"yes", "no"} and official_value is not None and record.get("complete", True) is True
        if not complete:
            obs["quality_flags"].append("incomplete_settlement")
        return [(obs, "settlements", {
            "status": inner.get("status") or kind, "outcome_id": outcome, "benchmark_id": record.get("index_id"),
            "official_value": official_value, "settlement_payout": payout,
            "finalized_at_ns": finalized, "complete": complete,
            "received_after_deadline": record.get("received_after_deadline"),
        })]
    if kind in CONTROL_KINDS:
        # Collector lifecycle and gaps have recorder provenance rather than exchange event provenance.
        reason = record.get("reason")
        obs = envelope(record, raw_id, ordinal, kind, provider=PROXY, venue=None,
                       receipt=receipt, reason=reason if reason != "completed" else None)
        return [(obs, None, None)]
    return None


def check_scalar_types(row, table):
    types = {schema.TEXT: str, schema.INT: int, schema.BOOL: bool}
    for key, value in row.items():
        expected = types.get(schema.TABLES[table][key])
        if value is not None and expected is not None and type(value) is not expected:
            raise ValueError(f"invalid type for {table}.{key}")
        if expected is int and value is not None and not -INT_MAX - 1 <= value <= INT_MAX:
            raise ValueError(f"integer outside range for {table}.{key}")


def scan(inputs):
    tables = {name: [] for name in schema.TABLES}
    seen = {}
    arrivals = {}
    for source in inputs:
        source_key = sha256(json_bytes([source["name"], source["sha256"]]))
        for number, raw in enumerate(io.BytesIO(source["decoded"]), 1):
            raw_id = f"{source_key}:{number}"
            row = {"raw_id": raw_id, "source_file": source["name"], "source_sha256": source["sha256"],
                   "line_number": number, "raw_bytes": raw}
            tables["raw_records"].append(row)
            identity = sha256(raw.strip())
            if identity in seen:
                row.update(disposition="duplicate", kind=seen[identity]["kind"], duplicate_of=seen[identity]["raw_id"])
                continue
            try:
                if not raw.strip():
                    row.update(disposition="blank")
                    continue
                checked = records.decode_record(raw)
                row["kind"] = checked["kind"]
                record = json.loads(raw, parse_float=Decimal, parse_constant=reject_constant)
                normalized = normalize(record, raw_id, len(tables["raw_records"]))
                for obs, table, payload in normalized or ():
                    check_scalar_types(obs, "observations")
                    if table is not None:
                        check_scalar_types(payload, table)
            except (ValueError, TypeError, InvalidOperation, UnicodeError, AttributeError, IndexError, KeyError) as error:
                row.update(disposition="invalid", reason=str(error))
                continue
            if normalized is None:
                row.update(disposition="unsupported")
                continue
            row.update(disposition="accepted")
            seen[identity] = row
            for observation, table, payload in normalized:
                key = (observation["capture_run_id"], observation["provider_id"])
                previous = arrivals.get(key)
                receipt = observation["received_at_ns"]
                if receipt is not None:
                    if previous is not None and receipt < previous:
                        observation["quality_flags"].append("receipt_order_regression")
                    arrivals[key] = max(previous, receipt) if previous is not None else receipt
                tables["observations"].append(observation)
                if table is not None:
                    tables[table].append({"observation_id": observation["observation_id"], **payload})
    return tables


def coverage(tables):
    observed = {}
    complete = set()
    by_id = {obs["observation_id"]: obs for obs in tables["observations"]}
    for table, rows in (("book", tables["book_events"]), ("settlement", tables["settlements"])):
        for item in rows:
            obs = by_id[item["observation_id"]]
            key = obs["capture_run_id"], obs["instrument_id"]
            if table == "book" and item["event_type"] == "snapshot":
                observed.setdefault(key, []).append((obs["scheduled_at_ns"], obs["received_at_ns"]))
            elif table == "settlement" and item["complete"]:
                complete.add(key)

    windows = []
    for item in tables["instrument_versions"]:
        obs = by_id[item["observation_id"]]
        key = obs["capture_run_id"], obs["instrument_id"]
        start, close, target = item["book_start_at_ns"], item["close_at_ns"], item["expected_book_slots"]
        slots = observed.get(key, [])
        covered = None
        missing = None
        if start is not None and close is not None and target is not None:
            covered = len({slot for slot, receipt in slots if slot is not None and receipt is not None
                           and start <= slot < close and (slot - start) % SECOND == 0
                           and (slot - start) // SECOND < target and slot <= receipt < close})
            missing = target - covered
        windows.append({
            "capture_run_id": key[0], "instrument_id": key[1], "start_at_ns": start, "close_at_ns": close,
            "expected_book_slots": target, "book_rows": len(slots), "covered_book_slots": covered,
            "missing_book_slots": missing, "complete_settlement_seen": key in complete,
        })
    return {
        "windows": windows,
        "raw_dispositions": dict(Counter(row["disposition"] for row in tables["raw_records"])),
        "quality_flags": dict(Counter(flag for row in tables["observations"] for flag in row["quality_flags"])),
    }


def input_contents(path: Path):
    inputs = []
    for source in records.paths_for(path):
        if not source.is_file() or not source.name.endswith((".jsonl", ".jsonl.gz")):
            raise ValueError(f"expected a JSONL capture file, got {source}")
        before = source.stat()
        content = source.read_bytes()
        after = source.stat()
        if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
            raise ValueError(f"input changed during export: {source}")
        decoded = gzip.decompress(content) if source.suffix == ".gz" else content
        inputs.append({
            "name": source.name, "sha256": sha256(content), "bytes": len(content),
            "decoded_sha256": sha256(decoded), "decoded": decoded,
        })
    if not inputs:
        raise ValueError("no JSONL capture files found")
    return inputs


def json_bytes(value) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def verify_existing(path: Path, identity) -> None:
    manifest = json.loads((path / "manifest.json").read_text())
    if manifest.get("identity") != identity or manifest.get("dataset_version") != path.name:
        raise ValueError(f"existing dataset identity mismatch: {path}")
    if manifest["tables"].keys() != schema.TABLES.keys():
        raise ValueError(f"existing dataset table list mismatch: {path}")
    for name, info in manifest["tables"].items():
        file = path / f"{name}.parquet"
        if info["path"] != file.name or file_sha(file) != info["sha256"]:
            raise ValueError(f"existing dataset file checksum mismatch: {file}")


def export(path: Path, out: Path) -> Path:
    inputs = input_contents(path)
    identity = {
        "dataset": DATASET, "schema_version": schema.SCHEMA_VERSION, "polars_version": pl.__version__,
        "inputs": [{key: value for key, value in source.items() if key != "decoded"} for source in inputs],
        "normalizer": {
            "export_e1.py": file_sha(Path(__file__)), "schema.py": file_sha(Path(schema.__file__)),
            "recorder_records.py": file_sha(Path(records.__file__)),
            "record_15m.py": file_sha(Path(records.__file__).with_name("record_15m.py")),
        },
    }
    dataset_version = f"kalshi-v{schema.SCHEMA_VERSION}-{sha256(json_bytes(identity))[:24]}"
    dest = out / dataset_version
    if dest.exists():
        verify_existing(dest, identity)
        return dest

    tables = scan(inputs)
    summaries = {}
    source_counts = Counter(row["source_file"] for row in tables["raw_records"])
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".e1-export-", dir=out) as staging:
        staged = Path(staging) / dataset_version
        staged.mkdir()
        for name, rows in tables.items():
            file = staged / f"{name}.parquet"
            frame = pl.DataFrame(rows, schema=schema.TABLES[name], strict=True)
            frame.write_parquet(file, compression="zstd")
            summaries[name] = {"path": file.name, "rows": frame.height, "bytes": file.stat().st_size,
                               "sha256": file_sha(file)}
        (staged / "manifest.json").write_bytes(json_bytes({
            "manifest_version": 1, "dataset_version": dataset_version, "identity": identity,
            "input_line_counts": dict(source_counts), "tables": summaries, "coverage": coverage(tables),
        }))
        try:
            staged.rename(dest)
        except OSError:
            if not dest.exists():
                raise
            verify_existing(dest, identity)
    return dest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="sealed .jsonl or .jsonl.gz file, or a folder of capture files")
    parser.add_argument("--out", type=Path, required=True, help="root for immutable dataset versions")
    args = parser.parse_args()
    try:
        print(export(args.capture, args.out))
    except (OSError, ValueError, pl.exceptions.PolarsError) as error:
        parser.exit(1, f"export failed: {error}\n")


if __name__ == "__main__":
    main()
