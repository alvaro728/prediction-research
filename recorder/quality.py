"""Report REST recorder coverage, timing, and settlement status as JSON."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import time
from collections import Counter, defaultdict
from pathlib import Path

from recorder.records import paths_for, read_records

SPOT_SOURCES = ("coinbase", "kraken", "proxy")


def timing_ms(seconds) -> dict:
    values = sorted(value * 1000 for value in seconds)
    if not values:
        return {"samples": 0}
    return {
        "samples": len(values),
        "p50_ms": round(values[math.ceil(len(values) * 0.50) - 1], 3),
        "p95_ms": round(values[math.ceil(len(values) * 0.95) - 1], 3),
        "max_ms": round(values[-1], 3),
    }


def percent(observed, expected):
    return round(100 * observed / expected, 3) if expected else None


def utc(value):
    return dt.datetime.fromtimestamp(value, dt.timezone.utc).isoformat(timespec="microseconds")


def window_quality(market, counts, observations, spot, spot_skips, settlement, end, now):
    expected = market.get("expected_book_slots")
    start, close = market.get("book_start_ts"), market.get("book_close_ts")
    in_window = observations
    if expected is not None:
        in_window = {slot: record for slot, record in observations.items() if start <= slot < close}
    books = [record for record in in_window.values() if record["kind"] == "book"]
    gaps = Counter(record["reason"] for record in in_window.values() if record["kind"] == "book_gap")
    pending = missing = None
    if expected is not None:
        slots = {start + offset for offset in range(expected)}
        remaining = slots.difference(in_window)
        pending = sum(slot + 1 > now for slot in remaining) if not end else 0
        missing = len(remaining) - pending + sum(gaps.values())
        if len(remaining) > pending:
            reason = "interrupted" if end and end.get("reason") != "completed" else "unaccounted"
            gaps[reason] += len(remaining) - pending
    quality = {
        "ticker": market["ticker"], "coin": market.get("coin"),
        "close_utc": utc(close) if close is not None else market.get("close_time"),
        "expected_book_slots": expected,
        "observed_book_slots": len(books),
        "missing_book_slots": missing,
        "pending_book_slots": pending,
        "meets_95pct_target": len(books) / expected >= 0.95 if expected and not pending else None,
        "missing_book_reasons": dict(gaps),
        "book_coverage_pct": percent(len(books), expected),
        "empty_books": sum(not (record["yes"] or record["no"]) for record in books),
        "one_sided_books": sum(bool(record["yes"]) != bool(record["no"]) for record in books),
        "book_attempts": sum("request_seconds" in record for record in in_window.values()),
        "book_request_duration": timing_ms(record["request_seconds"] for record in in_window.values()
                                           if "request_seconds" in record),
        "book_poll_start_lag": timing_ms(record["request_started_ts"] - record["scheduled_ts"]
                                         for record in in_window.values() if "request_started_ts" in record),
        "book_observation_lag": timing_ms(record["recv_ts"] - record["scheduled_ts"]
                                          for record in books if "scheduled_ts" in record),
        "settlement": {
            "result": settlement.get("result"), "expiration_value": settlement.get("expiration_value"),
            "complete": bool(settlement.get("complete", has_settlement(settlement))),
            "last_outcome": settlement.get("last_outcome"), "error_counts": dict(counts),
            "settlement_ts": settlement.get("settlement_ts"),
            "last_result_received_utc": settlement.get("recv_utc"),
            "received_after_deadline": settlement.get("received_after_deadline"),
            "result_receipt_after_close_seconds": round(settlement["recv_ts"] - close, 3)
            if close is not None and "recv_ts" in settlement else None,
        },
    }
    if expected is None:
        quality["coverage_note"] = "Expected slots or modern timing fields unavailable in legacy records"
        return quality

    spot_records = [spot[slot] for slot in range(math.ceil(start), math.ceil(close)) if slot in spot]
    spot_expected = math.ceil(close) - math.ceil(start)
    skipped = sum(max(0, min(math.ceil(close), end) - max(math.ceil(start), begin)) for begin, end in spot_skips)
    for name in SPOT_SOURCES:
        observed = sum(record.get(name) is not None for record in spot_records)
        source_records = [record.get("sources", {}).get(name, {}) for record in spot_records]
        arrivals = [(record["t"], (record if name == "proxy" else source).get("recv_ts"))
                    for record, source in zip(spot_records, source_records) if record.get(name) is not None]
        errors = Counter(source.get("reason", "missing_or_invalid_quote")
                         for record, source in zip(spot_records, source_records) if record.get(name) is None)
        if name == "proxy" and errors:
            errors = Counter(no_valid_source=sum(errors.values()))
        if skipped:
            errors["schedule_overrun"] += skipped
        unattempted = spot_expected - len(spot_records) - skipped
        if unattempted > 0:
            errors["not_attempted"] += unattempted
        quality.setdefault("spot_proxy", {})[name] = {
            "expected_slots": spot_expected, "observed_slots": observed,
            "missing_slots": spot_expected - observed,
            "coverage_pct": percent(observed, spot_expected), "missing_reasons": dict(errors),
            "observed_before_close": sum(received < close for _, received in arrivals if received is not None),
            "observation_lag": timing_ms(received - slot for slot, received in arrivals if received is not None),
            "request_duration": timing_ms(source["request_seconds"] for source in source_records
                                          if "request_seconds" in source),
        }
    return quality


def has_settlement(record):
    return record.get("result") in ("yes", "no") and record.get("expiration_value") not in (None, "")


def summarize(paths, run_id=None, quarantine: Path | None = None) -> dict:
    malformed = Counter()

    def invalid(path, number, raw):
        malformed[str(path)] += 1
        if quarantine is not None:
            quarantine.mkdir(parents=True, exist_ok=True)
            (quarantine / f"{path.name}.{number}.bin").write_bytes(raw)

    kinds = defaultdict(Counter)
    starts, ends, markets = {}, {}, {}
    observations, spots, skips = defaultdict(dict), defaultdict(dict), defaultdict(list)
    settlements, errors = defaultdict(dict), defaultdict(Counter)
    now = time.time()
    for record in read_records(paths, on_invalid=invalid):
        run = record.get("run_id", "legacy")
        if run_id is not None and run != run_id:
            continue
        record.pop("raw", None)
        kind = record["kind"]
        kinds[run][kind] += 1
        ticker, coin = record.get("ticker"), record.get("coin")
        key = run, ticker
        if kind == "run_start":
            starts[run] = record
        elif kind == "run_end":
            ends[run] = record
        elif kind == "market" and ticker:
            markets[key] = record
        elif kind in ("book", "book_gap") and ticker:
            slot = record.get("scheduled_ts", record.get("recv_ts"))
            if slot is not None and (slot not in observations[key] or kind == "book"):
                observations[key][slot] = record
        elif kind == "spot" and coin and "t" in record:
            for source in record.get("sources", {}).values():
                source.pop("raw", None)
            spots[run, coin][record["t"]] = record
        elif kind == "spot_gap":
            for symbol in record["coins"]:
                skips[run, symbol].append((record["from_slot"], record["until_slot"]))
        elif kind == "result" and ticker:
            settlements[key].update(record, last_outcome="result")
        elif kind == "settlement_incomplete" and ticker:
            settlements[key]["last_outcome"] = record["reason"]
        elif kind in ("settlement_error", "discovery_error"):
            errors[key][record.get("reason", kind)] += 1
    runs = []
    for run, counts in kinds.items():
        start, end = starts.get(run, {}), ends.get(run, {})
        windows = []
        for (market_run, ticker), market in markets.items():
            if run == market_run:
                windows.append(window_quality(market, errors[run, ticker], observations[run, ticker],
                                              spots[run, market.get("coin")], skips[run, market.get("coin")],
                                              settlements[run, ticker], end, now))
        known = [window for window in windows if window["expected_book_slots"] is not None]
        expected = sum(window["expected_book_slots"] for window in known)
        observed = sum(window["observed_book_slots"] for window in known)
        runs.append({
            "run_id": run, "started_utc": start.get("recv_utc"), "ended_utc": end.get("recv_utc"),
            "elapsed_seconds": round(end["recv_ts"] - start["recv_ts"], 3)
            if "recv_ts" in start and "recv_ts" in end else None,
            "stop_reason": end.get("reason"), "record_counts": dict(counts),
            "requested_windows": start.get("requested_windows"), "finished_windows": end.get("windows"),
            "discovery_error_counts": dict(errors[run, None]),
            "expected_book_slots": expected if known else None,
            "observed_book_slots": observed if known else sum(window["observed_book_slots"] for window in windows),
            "book_coverage_pct": percent(observed, expected),
            "settlement_results_received": sum(window["settlement"]["result"] in ("yes", "no") for window in windows),
            "settlements_complete": sum(window["settlement"]["complete"] for window in windows),
            "settlements_confirmed_on_time": sum(window["settlement"]["complete"]
                                                 and window["settlement"]["received_after_deadline"] is False
                                                 for window in windows),
            "settlements_expected": len(windows), "windows": windows,
        })
    return {"runs": runs, "malformed_lines_in_input": dict(malformed)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--run-id")
    parser.add_argument("--quarantine", type=Path, help="copy invalid input lines to this directory")
    args = parser.parse_args()
    paths = paths_for(args.path)
    if not paths or not all(path.is_file() for path in paths):
        parser.error("no recorder JSONL files found")
    report = summarize(paths, args.run_id, args.quarantine)
    if args.run_id and not report["runs"]:
        parser.error(f"run ID {args.run_id} not found")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
