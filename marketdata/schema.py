"""Version 1 column types. Timestamps are signed Unix nanoseconds in UTC."""

import polars as pl

SCHEMA_VERSION = 2
NUMBER = pl.Decimal(precision=38, scale=18)
TEXT, INT, BOOL = pl.String, pl.Int64, pl.Boolean

TABLES = {
    "raw_records": {
        "raw_id": TEXT, "source_file": TEXT, "source_sha256": TEXT, "line_number": INT,
        "raw_bytes": pl.Binary, "kind": TEXT, "disposition": TEXT, "reason": TEXT, "duplicate_of": TEXT,
    },
    "observations": {
        "observation_id": TEXT, "raw_id": TEXT, "observation_type": TEXT,
        "provider_id": TEXT, "dataset_id": TEXT, "venue_id": TEXT,
        "instrument_id": TEXT, "native_instrument_id": TEXT, "native_event_id": TEXT,
        "capture_run_id": TEXT, "ingest_ordinal": INT,
        "connection_id": TEXT, "subscription_id": TEXT, "source_seq": INT, "source_clock": TEXT,
        "source_ts_ns": INT, "source_ts_kind": TEXT, "published_at_ns": INT,
        "received_at_ns": INT, "available_at_ns": INT, "scheduled_at_ns": INT,
        "schema_version": INT, "quality_flags": pl.List(TEXT),
    },
    "instrument_versions": {
        "observation_id": TEXT, "venue_event_id": TEXT, "status": TEXT,
        "open_at_ns": INT, "close_at_ns": INT, "book_start_at_ns": INT, "expected_book_slots": INT,
        "rules_primary": TEXT, "rules_secondary": TEXT, "benchmark_id": TEXT,
        "strike_type": TEXT, "floor_strike": NUMBER, "price_grid": TEXT,
        "volume": NUMBER, "volume_24h": NUMBER, "open_interest": NUMBER,
    },
    "trades": {
        "observation_id": TEXT, "trade_id": TEXT, "yes_price": NUMBER, "no_price": NUMBER,
        "quantity": NUMBER, "taker_side": TEXT, "is_block_trade": BOOL,
    },
    "book_events": {
        "observation_id": TEXT, "event_type": TEXT, "requested_depth": INT,
        "best_yes_bid": NUMBER, "best_yes_ask": NUMBER, "yes_bid_size": NUMBER, "yes_ask_size": NUMBER,
        "size_after": NUMBER,
        "levels": pl.List(pl.Struct({"outcome_id": TEXT, "side": TEXT, "price": NUMBER, "quantity": NUMBER})),
    },
    "settlements": {
        "observation_id": TEXT, "status": TEXT, "outcome_id": TEXT, "benchmark_id": TEXT,
        "official_value": NUMBER, "settlement_payout": NUMBER, "finalized_at_ns": INT, "complete": BOOL, "received_after_deadline": BOOL,
    },
    "external_observations": {
        "observation_id": TEXT, "metric": TEXT, "units": TEXT,
        "value": NUMBER, "bid": NUMBER, "ask": NUMBER,
    },
}
