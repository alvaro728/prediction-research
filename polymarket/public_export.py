"""Parquet export for small Polymarket public API samples."""

from collections import Counter
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import subprocess
import tempfile
import time
from uuid import uuid4

import polars as pl

from marketdata.export_e1 import epoch_ns, exact, file_sha, iso_ns, sha256
from marketdata.schema import BOOL, INT, NUMBER, SCHEMA_VERSION, TABLES, TEXT


LEVELS = pl.List(pl.Struct({"side": TEXT, "price": NUMBER, "size": NUMBER}))
TABLE_TYPES = {
    "markets": {
        "gamma_id": TEXT, "slug": TEXT, "question": TEXT, "rules": TEXT,
        "resolution_source": TEXT, "closed": BOOL, "accepting_orders": BOOL, "fees_enabled": BOOL,
        "outcomes": pl.List(TEXT), "token_ids": pl.List(TEXT), "outcome_prices": pl.List(NUMBER),
        "liquidity": NUMBER, "volume": NUMBER, "volume_24h": NUMBER,
    },
    "tags": {"tag_id": TEXT, "slug": TEXT, "label": TEXT},
    "trades": {
        "wallet": TEXT, "side": TEXT, "outcome": TEXT, "price": NUMBER, "size": NUMBER,
        "transaction_hash": TEXT,
    },
    "prices": {"price": NUMBER, "bucket_seconds": INT},
    "activity": {
        "wallet": TEXT, "activity_type": TEXT, "side": TEXT, "price": NUMBER, "size": NUMBER,
        "usdc_size": NUMBER, "transaction_hash": TEXT,
    },
    "positions": {
        "wallet": TEXT, "status": TEXT, "size": NUMBER, "average_price": NUMBER,
        "current_price": NUMBER, "current_value": NUMBER, "last_event_at_ns": INT,
    },
    "books": {
        "event_type": TEXT, "book_hash": TEXT, "best_bid": NUMBER, "best_ask": NUMBER,
        "levels": LEVELS,
    },
    "fees": {"base_fee": NUMBER, "rate": NUMBER, "exponent": NUMBER, "taker_only": BOOL},
    "resolutions": {
        "status": TEXT, "question_id": TEXT, "payouts": pl.List(NUMBER),
        "oracle_price_raw": TEXT, "transaction_hash": TEXT, "log_index": TEXT,
    },
}
RAW = {
    "raw_id": TEXT, "sample": TEXT, "url": TEXT, "parameters_json": TEXT, "status": INT,
    "received_at_ns": INT, "elapsed_ms": INT, "raw_bytes": pl.Binary, "sha256": TEXT,
    "error": TEXT, "retry_after_seconds": pl.Float64,
}

# Required identity, plus exact Decimal fields to map and minimal completeness checks per type.
NUMERIC_FIELDS = {
    "markets": {"liquidity": "liquidityNum", "volume": "volumeNum", "volume_24h": "volume24hr"},
    "trades": {"price": "price", "size": "size"},
    "prices": {"price": "price"},
    "activity": {"price": "price", "size": "size", "usdc_size": "usdc_size"},
    "positions": {"size": "current_size", "average_price": "avg_price",
                  "current_price": "current_price", "current_value": "current_value"},
}
EXPECTED = {
    "markets": ("gamma_id", "question", "rules", "outcomes", "token_ids"),
    "tags": ("tag_id", "label"),
    "trades": ("price", "size", "side", "transaction_hash", "wallet"),
    "prices": ("price", "bucket_seconds"),
    "activity": ("wallet", "activity_type"),
    "positions": ("wallet", "size", "status"),
    "fees": (),
    "resolutions": ("status",),
    "books": (),
}


def decode_list(value):
    if value is None:
        return None
    result = json.loads(value, parse_float=Decimal) if isinstance(value, str) else value
    if not isinstance(result, list):
        raise ValueError("expected a list")
    return result


def token_string(value):
    if value is None:
        return None
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal():
        raise ValueError("expected a string token identifier")
    return value


def market_timestamp(value):
    # Gamma also serializes its UTC offset as +00.
    return iso_ns(value + ":00" if isinstance(value, str) and value.endswith("+00") else value)


def numeric_lists(value):
    items = decode_list(value)
    return [exact(item) for item in items] if items is not None else None


def normalize(kind, record, context):
    if not isinstance(record, dict):
        raise ValueError("expected an object")
    frame = context["frame"]
    sample = frame["sample"]
    native_condition = record.get("condition_id") or record.get("conditionId")
    if kind == "books":
        native_condition = native_condition or record.get("market")
    if kind == "fees":
        native_condition = native_condition or record.get("c")
    expected_condition = context.get("condition")
    if native_condition and expected_condition and native_condition.lower() != expected_condition.lower():
        raise ValueError("condition does not match request")
    condition = native_condition or expected_condition
    condition = condition.lower() if condition else None
    native_token = record.get("token_id") or record.get("asset_id")
    if native_token and context.get("token") and native_token != context["token"]:
        raise ValueError("outcome token does not match request")
    token = token_string(native_token or context.get("token"))
    stamp, time_kind = None, None
    fields = {name: exact(record.get(key)) for name, key in NUMERIC_FIELDS.get(kind, {}).items()}
    flags = []
    if kind == "markets":
        stamp, time_kind = market_timestamp(record.get("updatedAt")), "provider_market_update"
        fields.update(
            gamma_id=str(record["id"]) if record.get("id") is not None else None,
            slug=record.get("slug"), question=record.get("question"), rules=record.get("description"),
            resolution_source=record.get("resolutionSource"), closed=record.get("closed"),
            accepting_orders=record.get("acceptingOrders"), fees_enabled=record.get("feesEnabled"),
            outcomes=decode_list(record.get("outcomes")),
            token_ids=[token_string(x) for x in decode_list(record.get("clobTokenIds")) or []],
            outcome_prices=numeric_lists(record.get("outcomePrices")),
        )
        if fields["liquidity"] is None:
            fields["liquidity"] = exact(record.get("liquidity"))
        if fields["volume"] is None:
            fields["volume"] = exact(record.get("volume"))
        if len(fields["outcomes"] or []) != len(fields["token_ids"]):
            flags.append("outcome_token_count_mismatch")
    elif kind == "tags":
        stamp, time_kind = market_timestamp(record.get("updatedAt")), "provider_tag_update"
        fields.update(tag_id=str(record["id"]) if record.get("id") is not None else None,
                      slug=record.get("slug"), label=record.get("label"))
    elif kind in {"trades", "activity", "prices"}:
        stamp = epoch_ns(record.get("timestamp"))
        time_kind = {"trades": "trade_time", "activity": "activity_time", "prices": "chart_point"}[kind]
        if kind == "prices":
            fields["bucket_seconds"] = record.get("resolution_seconds")
            params = json.loads(frame["parameters_json"])
            if stamp is not None and not params["start"] <= stamp // 1_000_000_000 < params["end"]:
                flags.append("outside_requested_window")
        else:
            fields.update(wallet=record.get("proxy_wallet") or record.get("user"),
                          transaction_hash=record.get("transaction_hash"), side=record.get("side"))
            if kind == "trades":
                fields["outcome"] = record.get("outcome")
            else:
                fields["activity_type"] = record.get("type")
    elif kind == "positions":
        fields.update(wallet=record.get("proxy_wallet") or record.get("user") or context.get("wallet"),
                      status=record.get("status"), last_event_at_ns=epoch_ns(record.get("last_event_at")))
    elif kind == "resolutions":
        resolved = record.get("resolved_at")
        update = record.get("last_update_timestamp")
        stamp = (market_timestamp(resolved) if resolved else
                 (epoch_ns(update) if update and str(update).isdecimal() else market_timestamp(update)))
        time_kind = "resolved_at" if resolved else "resolution_last_update"
        fields.update(status=record.get("status"), question_id=record.get("question_id"),
                      oracle_price_raw=record.get("price"), log_index=record.get("log_index"),
                      payouts=numeric_lists(record.get("payouts")), transaction_hash=record.get("transaction_hash"))
        if not fields["payouts"]:
            flags.append("missing_official_payouts")
        elif (any(value is None or value < 0 for value in fields["payouts"])
              or (context.get("outcome_count") and len(fields["payouts"]) != context["outcome_count"])):
            flags.append("invalid_official_payout_vector")
    elif kind == "fees":
        fee = record.get("fd") or {}
        fields.update(base_fee=exact(record.get("base_fee")), rate=exact(fee.get("r")),
                      exponent=exact(fee.get("e")), taker_only=fee.get("to"))
        if fields["base_fee"] is None and fields["rate"] is None:
            flags.append("missing_fee_rate")
    elif kind == "books":
        stamp, time_kind = epoch_ns(record.get("timestamp"), scale=1_000_000), "book_time"
        event_type = context.get("event_type", "rest_snapshot")
        if event_type == "ws_level":
            side = {"BUY": "bid", "SELL": "ask"}[record["side"]]
            levels = [level(side, record)]
            best_bid, best_ask = exact(record.get("best_bid")), exact(record.get("best_ask"))
            if not context.get("has_snapshot"):
                flags.append("before_initial_snapshot")
        else:
            levels = [level(side, entry) for side in ("bid", "ask") for entry in record[f"{side}s"]]
            best_bid = max((x["price"] for x in levels if x["side"] == "bid" and x["size"]), default=None)
            best_ask = min((x["price"] for x in levels if x["side"] == "ask" and x["size"]), default=None)
        fields.update(event_type=event_type, book_hash=record.get("hash"),
                      best_bid=best_bid, best_ask=best_ask, levels=levels)
        if context.get("connection"):
            flags.append("unsequenced_book")
    if stamp is None:
        flags.append("missing_source_time")
    elif stamp > frame["received_at_ns"]:
        flags.append("source_after_receipt")
    if not condition:
        flags.append("missing_condition")
    if token is None and kind in {"books", "prices", "positions", "trades"}:
        flags.append("missing_token")
    flags.extend(f"missing_{key}" for key in EXPECTED[kind] if fields.get(key) in (None, "", []))
    if kind == "positions":
        flags.append("current_wallet_snapshot")
    if kind in {"activity", "positions"} and context.get("wallet_from_recent_trade"):
        flags.append("wallet_selected_from_recent_trade")
    return condition, token, stamp, time_kind, fields, flags


def level(side, record):
    price, size = exact(record["price"]), exact(record["size"])
    if price is None or size is None or not 0 <= price <= 1 or size < 0:
        raise ValueError("invalid book level")
    return {"side": side, "price": price, "size": size}


class Capture:
    def __init__(self):
        self.run_id = uuid4().hex
        self.started = time.time_ns()
        self.frames = []
        self.samples = {}
        self.issues = []
        self.observations = []
        self.tables = {name: [] for name in TABLE_TYPES}
        self.coverage = {}
        self.seen = {}

    def raw(self, sample, url, params, body, received, **details):
        frame = {
            "raw_id": f"{self.run_id}:raw:{len(self.frames) + 1}", "sample": sample, "url": url,
            "parameters_json": json.dumps(params or {}, sort_keys=True), "raw_bytes": body,
            "sha256": sha256(body), "received_at_ns": received, **details,
        }
        self.frames.append(frame)
        return frame

    def issue(self, sample, reason, frame=None):
        self.issues.append({"sample": sample, "reason": reason, "raw_id": frame["raw_id"] if frame else None})

    def add(self, kind, frame, record, **context):
        try:
            condition, token, stamp, time_kind, fields, flags = normalize(kind, record, {**context, "frame": frame})
            # Validate individual records so schema drift cannot prevent publishing raw bytes.
            row = pl.DataFrame([fields], schema=TABLE_TYPES[kind], strict=True).row(0, named=True)
            if any(row[key] is None and value is not None for key, value in fields.items()):
                raise ValueError("invalid typed field")
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError, InvalidOperation, pl.exceptions.PolarsError) as exc:
            self.issue(frame["sample"], f"invalid_{kind}:{type(exc).__name__}", frame)
            return False
        sample = frame["sample"]
        ordinal = len(self.observations) + 1
        observation_id = f"{self.run_id}:{ordinal}"
        # Preserve repeated rows. Full content equality is only an overlap signal.
        content = json.dumps(record, sort_keys=True, default=str, separators=(",", ":"))
        fingerprint = (sample, sha256(content.encode()))
        if fingerprint in self.seen and self.seen[fingerprint] != frame["raw_id"]:
            flags.append("repeated_payload_across_frames")
        self.seen.setdefault(fingerprint, frame["raw_id"])
        provider = (
            "polymarket_ws" if context.get("connection") else
            "polymarket_data_v2" if "/v2/" in frame["url"] else
            "polymarket_gamma" if "gamma-api." in frame["url"] else "polymarket_clob"
        )
        native_event = record.get("event_id")
        if kind == "markets":
            events = record.get("events")
            if isinstance(events, list) and len(events) == 1 and isinstance(events[0], dict):
                native_event = events[0].get("id")
        self.observations.append({
            "observation_id": observation_id, "raw_id": frame["raw_id"], "observation_type": kind,
            "provider_id": provider, "dataset_id": "polymarket_public", "venue_id": "polymarket",
            "instrument_id": f"polymarket:{condition}" if condition else None,
            "native_instrument_id": condition,
            "native_event_id": str(native_event) if native_event is not None else None,
            "capture_run_id": self.run_id,
            "ingest_ordinal": ordinal, "connection_id": context.get("connection"),
            "subscription_id": context.get("connection"),
            "source_ts_ns": stamp, "source_ts_kind": time_kind if stamp is not None else None,
            "received_at_ns": frame["received_at_ns"], "available_at_ns": None,
            "schema_version": SCHEMA_VERSION, "quality_flags": flags, "sample": sample, "token_id": token,
            "raw_row_index": context.get("row_index", 0), "raw_child_index": context.get("child_index"),
        })
        self.tables[kind].append({"observation_id": observation_id, **row})
        coverage = self.coverage.setdefault(sample, {
            "normalized_rows": 0, "missing_source_time": 0, "min_source_ts_ns": None,
            "max_source_ts_ns": None,
        })
        coverage["normalized_rows"] += 1
        if stamp is None:
            coverage["missing_source_time"] += 1
        else:
            for key, choose in (("min_source_ts_ns", min), ("max_source_ts_ns", max)):
                coverage[key] = stamp if coverage[key] is None else choose(coverage[key], stamp)
        return True

    def ws_event(self, frame, event, condition, tokens, connection, observed, *, row_index=0):
        if not isinstance(event, dict) or event.get("market") != condition:
            self.issue("websocket", "invalid_event_or_condition", frame)
            return
        if event.get("event_type") == "book":
            token = event.get("asset_id")
            if token in tokens and self.add("books", frame, event, condition=condition,
                                            connection=connection, event_type="ws_snapshot",
                                            row_index=row_index):
                observed.add(token)
        elif event.get("event_type") == "price_change":
            changes = event.get("price_changes")
            if not isinstance(changes, list):
                self.issue("websocket", "invalid_price_changes", frame)
                return
            for child_index, change in enumerate(changes):
                if not isinstance(change, dict):
                    self.issue("websocket", "invalid_price_change", frame)
                elif change.get("asset_id") in tokens:
                    self.add("books", frame, {**change, "timestamp": event.get("timestamp")},
                             condition=condition, connection=connection, event_type="ws_level",
                             has_snapshot=change["asset_id"] in observed, row_index=row_index,
                             child_index=child_index)

    def write(self, output):
        output = output.resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".polymarket-", dir=output.parent) as staging:
            root = Path(staging) / "dataset"
            root.mkdir()
            files = {}
            tables = {
                "raw": (self.frames, RAW),
                "observations": (self.observations, {**TABLES["observations"], "sample": TEXT, "token_id": TEXT,
                                                    "raw_row_index": INT, "raw_child_index": INT}),
            }
            for name, rows in self.tables.items():
                tables[name] = (rows, {"observation_id": TEXT, **TABLE_TYPES[name]})
            for name, (rows, schema) in tables.items():
                path = root / f"{name}.parquet"
                pl.DataFrame(rows, schema=schema, strict=True).write_parquet(path, compression="zstd")
                files[path.name] = {"rows": len(rows), "bytes": path.stat().st_size, "sha256": file_sha(path)}
            revision = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parent,
                capture_output=True, text=True, check=False,
            ).stdout.strip()
            manifest = {
                "schema_version": 2, "observation_schema_version": SCHEMA_VERSION,
                "run_id": self.run_id, "git_head": revision or None,
                "capture_code_sha256": {
                    name: file_sha(Path(__file__).with_name(name)) for name in ("public_api.py", "public_export.py")
                },
                "started_at_ns": self.started, "finished_at_ns": time.time_ns(), "tables": files,
                "raw_payload_bytes": sum(len(frame["raw_bytes"]) for frame in self.frames),
                "http_status_counts": dict(Counter(str(f["status"]) for f in self.frames if f.get("status") is not None)),
                "quality_flag_counts": dict(Counter(flag for r in self.observations for flag in r["quality_flags"])),
                "samples": {key: {**self.samples.get(key, {}), **self.coverage.get(key, {})}
                            for key in self.samples.keys() | self.coverage.keys()},
                "issues": self.issues,
            }
            (root / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
            if output.exists():
                raise FileExistsError(output)
            root.rename(output)
