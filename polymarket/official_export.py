"""Normalize a bounded Polymarket official-API sample into Parquet.

Follows the shared observation contract in docs/data-architecture.md: UTC
nanoseconds, a source timestamp and a receipt timestamp on every row, exact
decimals, and token ids kept as strings. This module does not import or write
the E1 tables.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import polars as pl

SCHEMA_VERSION = 1
NUMBER = pl.Decimal(precision=38, scale=18)
TEXT, INT, BOOL = pl.String, pl.Int64, pl.Boolean
FLAGS = pl.List(TEXT)
LEVELS = pl.List(pl.Struct({"side": TEXT, "price": NUMBER, "quantity": NUMBER}))

OBSERVATIONS = {
    "observation_id": TEXT, "provider_id": TEXT, "dataset_id": TEXT, "venue_id": TEXT,
    "observation_type": TEXT, "instrument_id": TEXT, "native_instrument_id": TEXT,
    "native_event_id": TEXT, "native_token_id": TEXT,
    "source_ts_ns": INT, "source_ts_kind": TEXT, "received_at_ns": INT,
    "schema_version": INT, "quality_flags": FLAGS,
}
MARKETS = {
    "observation_id": TEXT, "gamma_market_id": TEXT, "condition_id": TEXT, "event_id": TEXT,
    "question": TEXT, "slug": TEXT, "description": TEXT, "resolution_source": TEXT,
    "outcomes": TEXT, "token_ids": TEXT, "tags": TEXT,
    "start_at_ns": INT, "end_at_ns": INT, "created_at_ns": INT, "updated_at_ns": INT,
    "fees_enabled": BOOL, "fee_type": TEXT, "fee_rate": NUMBER, "fee_exponent": NUMBER,
    "fee_taker_only": BOOL, "fee_rebate_rate": NUMBER,
    "liquidity": NUMBER, "volume": NUMBER, "volume_24h": NUMBER,
    "spread": NUMBER, "best_bid": NUMBER, "best_ask": NUMBER,
    "tick_size": NUMBER, "min_order_size": NUMBER,
    "active": BOOL, "closed": BOOL, "accepting_orders": BOOL,
}
EVENTS = {
    "observation_id": TEXT, "event_id": TEXT, "title": TEXT, "slug": TEXT,
    "category": TEXT, "tags": TEXT, "description": TEXT,
}
TRADES = {
    "observation_id": TEXT, "transaction_hash": TEXT, "proxy_wallet": TEXT, "side": TEXT,
    "token_id": TEXT, "condition_id": TEXT, "outcome": TEXT, "outcome_index": INT,
    "price": NUMBER, "size": NUMBER, "taker_only_request": BOOL,
}
PRICES = {
    "observation_id": TEXT, "token_id": TEXT, "price": NUMBER, "resolution_seconds": INT,
}
POSITIONS = {
    "observation_id": TEXT, "proxy_wallet": TEXT, "condition_id": TEXT, "token_id": TEXT,
    "outcome": TEXT, "status": TEXT, "size": NUMBER, "avg_price": NUMBER,
    "current_price": NUMBER, "current_value": NUMBER, "realized_pnl": NUMBER,
    "unrealized_pnl": NUMBER, "first_entry_at_ns": INT, "last_event_at_ns": INT,
    "snapshot_date": TEXT, "price_source": TEXT,
}
ACTIVITY = {
    "observation_id": TEXT, "proxy_wallet": TEXT, "activity_type": TEXT, "side": TEXT,
    "token_id": TEXT, "condition_id": TEXT, "price": NUMBER, "size": NUMBER, "usdc_size": NUMBER,
    "transaction_hash": TEXT,
}
BOOKS = {
    "observation_id": TEXT, "event_type": TEXT, "token_id": TEXT, "condition_id": TEXT,
    "book_hash": TEXT, "n_bids": INT, "n_asks": INT,
    "best_bid": NUMBER, "best_ask": NUMBER, "tick_size": NUMBER, "min_order_size": NUMBER,
    "last_trade_price": NUMBER, "neg_risk": BOOL, "levels": LEVELS,
}
QUOTES = {
    "observation_id": TEXT, "metric": TEXT, "token_id": TEXT, "value": NUMBER, "detail": TEXT,
}
RESOLUTIONS = {
    "observation_id": TEXT, "condition_id": TEXT, "status": TEXT, "resolved_at_ns": INT,
    "resolution_source": TEXT, "proposed_price": NUMBER, "payouts": TEXT,
}
SERVICE = {
    "observation_id": TEXT, "lag_seconds": INT, "age_seconds": INT, "chain_id": INT,
    "max_synced_block": INT,
}
TAGS = {"observation_id": TEXT, "tag_id": TEXT, "label": TEXT, "slug": TEXT}

TABLES = {
    "observations": OBSERVATIONS, "markets": MARKETS, "events": EVENTS, "trades": TRADES,
    "prices": PRICES, "positions": POSITIONS, "activity": ACTIVITY, "book_events": BOOKS,
    "quotes": QUOTES, "resolutions": RESOLUTIONS, "service_status": SERVICE, "tags": TAGS,
}
PROVIDER = "polymarket"
DATASET = "official_api_poc"
VENUE = "polymarket_global"
LEVEL_CAP = 5


def publish(captures: list[dict], out: Path) -> Path:
    """Write one immutable version directory. Refuses to replace a different manifest."""
    rows = normalize(captures)
    out.mkdir(parents=True, exist_ok=True)
    manifest_path = out / "manifest.json"
    if manifest_path.exists():
        raise FileExistsError(f"refusing to overwrite {manifest_path}")
    staging = out / ".staging"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir()
    tables = {}
    for name, schema in TABLES.items():
        frame = pl.DataFrame(rows[name], schema=schema) if rows[name] else pl.DataFrame(schema=schema)
        path = staging / f"{name}.parquet"
        frame.write_parquet(path)
        tables[name] = {"path": f"{name}.parquet", "rows": frame.height, "sha256": _sha256(path)}
    manifest = {
        "schema": "polymarket_official_poc",
        "schema_version": SCHEMA_VERSION,
        "provider_id": PROVIDER,
        "dataset_id": DATASET,
        "venue_id": VENUE,
        "tables": tables,
    }
    (staging / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    for path in staging.iterdir():
        path.rename(out / path.name)
    staging.rmdir()
    return out


def normalize(captures: list[dict]) -> dict[str, list[dict]]:
    rows = {name: [] for name in TABLES}
    for capture in captures:
        provider = capture.get("provider")
        endpoint = capture.get("endpoint") or ""
        if provider == "clob_ws":
            _ws(rows, capture)
        elif provider == "gamma" and endpoint.startswith("/markets"):
            for market in _as_list(capture.get("body")):
                _market(rows, capture, market)
        elif provider == "gamma" and endpoint.startswith("/events"):
            for event in _as_list(capture.get("body")):
                _event(rows, capture, event)
        elif provider == "gamma" and endpoint.startswith("/tags"):
            for tag in _as_list(capture.get("body")):
                _tag(rows, capture, tag)
        elif provider == "data_v2":
            _data(rows, capture, endpoint)
        elif provider == "clob":
            _clob(rows, capture, endpoint)
    return rows


def _obs(rows, capture, kind, *, condition=None, event=None, token=None, source_ns=None,
         source_kind=None, flags=None, extra=None) -> str:
    flags = list(flags or [])
    if source_ns is None and "missing_source_ts" not in flags:
        flags.append("missing_source_ts")
    observation_id = _oid(
        kind, condition, event, token, source_ns, source_kind,
        capture.get("received_at_ns"), extra,
    )
    rows["observations"].append({
        "observation_id": observation_id,
        "provider_id": PROVIDER,
        "dataset_id": DATASET,
        "venue_id": VENUE,
        "observation_type": kind,
        "instrument_id": f"polymarket:condition:{condition}" if condition else None,
        "native_instrument_id": condition,
        "native_event_id": event,
        "native_token_id": _token(token),
        "source_ts_ns": source_ns,
        "source_ts_kind": source_kind,
        "received_at_ns": int(capture["received_at_ns"]),
        "schema_version": SCHEMA_VERSION,
        "quality_flags": flags,
    })
    return observation_id


def _market(rows, capture, market: dict) -> None:
    if not isinstance(market, dict) or "conditionId" not in market and "condition_id" not in market:
        return
    condition = market.get("conditionId") or market.get("condition_id")
    updated = _time_ns(market.get("updatedAt"))
    created = _time_ns(market.get("createdAt"))
    schedule = market.get("feeSchedule") or {}
    if isinstance(schedule, str):
        schedule = json.loads(schedule)
    outcomes = _json_list(market.get("outcomes"))
    tokens = _json_list(market.get("clobTokenIds"))
    event = _first_event(market)
    oid = _obs(
        rows, capture, "market", condition=condition, event=event.get("id"),
        source_ns=updated or created, source_kind="gamma_updated_at" if updated else "gamma_created_at",
        extra=market.get("id"),
    )
    rows["markets"].append({
        "observation_id": oid,
        "gamma_market_id": _text(market.get("id")),
        "condition_id": condition,
        "event_id": _text(event.get("id")),
        "question": market.get("question"),
        "slug": market.get("slug"),
        "description": market.get("description"),
        "resolution_source": market.get("resolutionSource") or None,
        "outcomes": json.dumps(outcomes),
        "token_ids": json.dumps(tokens),
        "tags": None,
        "start_at_ns": _time_ns(market.get("startDate")),
        "end_at_ns": _time_ns(market.get("endDate")),
        "created_at_ns": created,
        "updated_at_ns": updated,
        "fees_enabled": market.get("feesEnabled"),
        "fee_type": market.get("feeType"),
        "fee_rate": _dec(schedule.get("rate")),
        "fee_exponent": _dec(schedule.get("exponent")),
        "fee_taker_only": schedule.get("takerOnly"),
        "fee_rebate_rate": _dec(schedule.get("rebateRate")),
        "liquidity": _dec(market.get("liquidityNum")),
        "volume": _dec(market.get("volumeNum")),
        "volume_24h": _dec(market.get("volume24hr")),
        "spread": _dec(market.get("spread")),
        "best_bid": _dec(market.get("bestBid")),
        "best_ask": _dec(market.get("bestAsk")),
        "tick_size": _dec(market.get("orderPriceMinTickSize")),
        "min_order_size": _dec(market.get("orderMinSize")),
        "active": market.get("active"),
        "closed": market.get("closed"),
        "accepting_orders": market.get("acceptingOrders"),
    })


def _event(rows, capture, event: dict) -> None:
    if not isinstance(event, dict) or "id" not in event:
        return
    tags = _tag_labels(event.get("tags"))
    oid = _obs(
        rows, capture, "event", event=_text(event.get("id")),
        source_ns=_time_ns(event.get("updatedAt") or event.get("createdAt")),
        source_kind="gamma_event_updated_at",
    )
    rows["events"].append({
        "observation_id": oid,
        "event_id": _text(event.get("id")),
        "title": event.get("title"),
        "slug": event.get("slug"),
        "category": event.get("category"),
        "tags": json.dumps(tags),
        "description": event.get("description"),
    })


def _tag(rows, capture, tag: dict) -> None:
    if not isinstance(tag, dict):
        return
    oid = _obs(
        rows, capture, "tag", source_ns=None, source_kind=None,
        flags=["catalog_snapshot"], extra=tag.get("id"),
    )
    rows["tags"].append({
        "observation_id": oid,
        "tag_id": _text(tag.get("id")),
        "label": tag.get("label"),
        "slug": tag.get("slug"),
    })


def _data(rows, capture, endpoint: str) -> None:
    body = capture.get("body") or {}
    data = body.get("data") if isinstance(body, dict) else None
    params = capture.get("params") or {}
    if endpoint == "/v2/trades":
        for trade in data or []:
            _trade(rows, capture, trade, params)
    elif endpoint == "/v2/prices-history":
        for point in data or []:
            _price(rows, capture, params.get("token_id"), point)
    elif endpoint == "/v2/positions":
        for position in data or []:
            _position(rows, capture, position, snapshot_date=None)
    elif endpoint == "/v2/positions/snapshot":
        for position in data or []:
            _position(rows, capture, position, snapshot_date=params.get("date"))
    elif endpoint == "/v2/activity":
        for item in data or []:
            _activity(rows, capture, item)
    elif endpoint == "/v2/holders":
        for holder in _holder_rows(data):
            _holder(rows, capture, holder)
    elif endpoint == "/v2/oi":
        for item in data or []:
            _quote_row(rows, capture, "open_interest", item.get("condition_id"), None, item.get("value"),
                       source_ns=None, source_kind=None, flags=["point_in_time_balance"])
    elif endpoint == "/v2/resolutions":
        for item in data or []:
            _resolution(rows, capture, item)
    elif endpoint == "/v2/value":
        payload = data if isinstance(data, dict) else (data[0] if isinstance(data, list) and data else {})
        _quote_row(rows, capture, "portfolio_value", None, None, (payload or {}).get("value"),
                   source_ns=None, source_kind=None, flags=["marked_portfolio"])
    elif endpoint == "/v2/status":
        _status(rows, capture, data or {})


def _trade(rows, capture, trade: dict, params: dict) -> None:
    ts = _epoch_ns(trade.get("timestamp"))
    taker_only = _bool_param(params.get("taker_only"))
    flags = ["taker_side_only"] if taker_only is not False else []
    oid = _obs(
        rows, capture, "trade", condition=trade.get("condition_id"), token=trade.get("token_id"),
        source_ns=ts, source_kind="block_timestamp", flags=flags,
        extra=[trade.get("transaction_hash"), trade.get("side"), trade.get("proxy_wallet"), str(trade.get("size"))],
    )
    rows["trades"].append({
        "observation_id": oid,
        "transaction_hash": trade.get("transaction_hash"),
        "proxy_wallet": trade.get("proxy_wallet"),
        "side": trade.get("side"),
        "token_id": _token(trade.get("token_id")),
        "condition_id": trade.get("condition_id"),
        "outcome": trade.get("outcome"),
        "outcome_index": trade.get("outcome_index"),
        "price": _dec(trade.get("price")),
        "size": _dec(trade.get("size")),
        "taker_only_request": True if taker_only is None else taker_only,
    })


def _price(rows, capture, token, point: dict) -> None:
    ts = _epoch_ns(point.get("timestamp") if "timestamp" in point else point.get("t"))
    price = point.get("price") if "price" in point else point.get("p")
    oid = _obs(
        rows, capture, "price", token=token, source_ns=ts, source_kind="price_observation",
        extra=[str(price), point.get("resolution_seconds")],
    )
    rows["prices"].append({
        "observation_id": oid,
        "token_id": _token(token),
        "price": _dec(price),
        "resolution_seconds": point.get("resolution_seconds"),
    })


def _position(rows, capture, position: dict, snapshot_date) -> None:
    last = _epoch_ns(position.get("last_event_at")) or _time_ns(position.get("last_event_at"))
    first = _epoch_ns(position.get("first_entry_at")) or _time_ns(position.get("first_entry_at"))
    kind = "position_snapshot" if snapshot_date else "position"
    source = _time_ns(snapshot_date, end_of_utc_day=True) if snapshot_date else last
    source_kind = "snapshot_day_end" if snapshot_date else "last_event_at"
    token = position.get("token_id") or position.get("asset")
    oid = _obs(
        rows, capture, kind, condition=position.get("condition_id"), token=token,
        event=_text(position.get("event_id")), source_ns=source, source_kind=source_kind,
        extra=[position.get("outcome"), snapshot_date, str(position.get("current_size") or position.get("size"))],
    )
    rows["positions"].append({
        "observation_id": oid,
        "proxy_wallet": position.get("proxy_wallet") or (capture.get("params") or {}).get("user"),
        "condition_id": position.get("condition_id"),
        "token_id": _token(token),
        "outcome": position.get("outcome"),
        "status": position.get("status"),
        "size": _dec(position.get("current_size") if "current_size" in position else position.get("size")),
        "avg_price": _dec(position.get("avg_price")),
        "current_price": _dec(position.get("current_price") if "current_price" in position else position.get("price")),
        "current_value": _dec(position.get("current_value")),
        "realized_pnl": _dec(position.get("realized_pnl")),
        "unrealized_pnl": _dec(position.get("unrealized_pnl")),
        "first_entry_at_ns": first,
        "last_event_at_ns": last,
        "snapshot_date": snapshot_date,
        "price_source": position.get("price_source"),
    })


def _activity(rows, capture, item: dict) -> None:
    ts = _epoch_ns(item.get("timestamp"))
    oid = _obs(
        rows, capture, "activity", condition=item.get("condition_id"), token=item.get("token_id"),
        source_ns=ts, source_kind="block_timestamp",
        extra=[item.get("type"), item.get("transaction_hash"), item.get("side"), str(item.get("size"))],
    )
    rows["activity"].append({
        "observation_id": oid,
        "proxy_wallet": item.get("proxy_wallet"),
        "activity_type": item.get("type"),
        "side": item.get("side"),
        "token_id": _token(item.get("token_id")),
        "condition_id": item.get("condition_id"),
        "price": _dec(item.get("price")),
        "size": _dec(item.get("size")),
        "usdc_size": _dec(item.get("usdc_size")),
        "transaction_hash": item.get("transaction_hash"),
    })


def _holder(rows, capture, holder: dict) -> None:
    oid = _obs(
        rows, capture, "holder", token=holder.get("token_id"),
        source_ns=None, source_kind=None, flags=["point_in_time_balance"],
        extra=[holder.get("proxy_wallet"), str(holder.get("amount"))],
    )
    rows["positions"].append({
        "observation_id": oid,
        "proxy_wallet": holder.get("proxy_wallet"),
        "condition_id": (capture.get("params") or {}).get("condition"),
        "token_id": _token(holder.get("token_id")),
        "outcome": None,
        "status": "HOLDER",
        "size": _dec(holder.get("amount")),
        "avg_price": _dec(holder.get("avg_price")),
        "current_price": _dec(holder.get("current_price")),
        "current_value": _dec(holder.get("current_value")),
        "realized_pnl": _dec(holder.get("realized_pnl")),
        "unrealized_pnl": _dec(holder.get("unrealized_pnl")),
        "first_entry_at_ns": None,
        "last_event_at_ns": None,
        "snapshot_date": None,
        "price_source": None,
    })


def _resolution(rows, capture, item: dict) -> None:
    resolved = _epoch_ns(item.get("resolved_at")) or _time_ns(item.get("resolved_at"))
    updated = _epoch_ns(item.get("last_update_timestamp")) or _time_ns(item.get("last_update_timestamp"))
    oid = _obs(
        rows, capture, "resolution", condition=item.get("condition_id"),
        source_ns=resolved or updated, source_kind="resolved_at" if resolved else "resolution_updated_at",
        extra=item.get("status"),
    )
    rows["resolutions"].append({
        "observation_id": oid,
        "condition_id": item.get("condition_id"),
        "status": item.get("status"),
        "resolved_at_ns": resolved,
        "resolution_source": item.get("resolution_source"),
        "proposed_price": _dec(item.get("proposed_price")),
        "payouts": json.dumps(item.get("payouts"), default=str) if item.get("payouts") is not None else None,
    })


def _status(rows, capture, data: dict) -> None:
    computed = _time_ns(data.get("computed_at"))
    serving = data.get("serving") or {}
    ingestion = data.get("ingestion") or {}
    oid = _obs(rows, capture, "service_status", source_ns=computed, source_kind="status_computed_at")
    rows["service_status"].append({
        "observation_id": oid,
        "lag_seconds": serving.get("lag_seconds"),
        "age_seconds": data.get("age_seconds"),
        "chain_id": ingestion.get("chain_id"),
        "max_synced_block": ingestion.get("max_synced_block"),
    })


def _clob(rows, capture, endpoint: str) -> None:
    body = capture.get("body")
    params = capture.get("params") or {}
    token = params.get("token_id") or params.get("market")
    if endpoint == "/book" and isinstance(body, dict):
        _book(rows, capture, body, "snapshot")
    elif endpoint == "/prices-history" and isinstance(body, dict):
        for point in body.get("history") or []:
            _price(rows, capture, token, point)
    elif endpoint == "/fee-rate" and isinstance(body, dict):
        value = body.get("base_fee") if "base_fee" in body else body.get("fee_rate_bps")
        _quote_row(rows, capture, "fee_rate_bps", None, token, value, detail=json.dumps(body, default=str))
    else:
        metric = {
            "/spread": "spread", "/tick-size": "tick_size", "/midpoint": "midpoint", "/price": "price",
        }.get(endpoint)
        if metric and isinstance(body, dict):
            _quote_row(rows, capture, metric, None, token, _first_number(body))


def _book(rows, capture, body: dict, event_type: str) -> None:
    bids = _levels(body.get("bids"), "bid")
    asks = _levels(body.get("asks"), "ask")
    token = body.get("asset_id") or body.get("assetId") or (capture.get("params") or {}).get("token_id")
    condition = body.get("market") or body.get("condition_id") or body.get("conditionId")
    ts = _epoch_ns(body.get("timestamp"))
    flags = []
    kept = _top(bids, asks)
    if len(bids) + len(asks) > len(kept):
        flags.append("book_levels_truncated")
    oid = _obs(
        rows, capture, "book_" + event_type, condition=condition, token=token,
        source_ns=ts, source_kind="book_timestamp", flags=flags,
        extra=[event_type, body.get("hash"), len(bids), len(asks)],
    )
    best_bid = max((price for _side, price, _qty in bids), default=None)
    best_ask = min((price for _side, price, _qty in asks), default=None)
    rows["book_events"].append({
        "observation_id": oid,
        "event_type": event_type,
        "token_id": _token(token),
        "condition_id": condition,
        "book_hash": body.get("hash"),
        "n_bids": len(bids),
        "n_asks": len(asks),
        "best_bid": best_bid,
        "best_ask": best_ask,
        "tick_size": _dec(body.get("tick_size") or body.get("tickSize")),
        "min_order_size": _dec(body.get("min_order_size") or body.get("minOrderSize")),
        "last_trade_price": _dec(body.get("last_trade_price") or body.get("lastTradePrice")),
        "neg_risk": body.get("neg_risk") if "neg_risk" in body else body.get("negRisk"),
        "levels": [{"side": side, "price": price, "quantity": qty} for side, price, qty in kept],
    })


def _ws(rows, capture) -> None:
    body = capture.get("body")
    events = body if isinstance(body, list) else [body]
    for event in events:
        if not isinstance(event, dict):
            continue
        kind = event.get("event_type") or event.get("type")
        if kind == "book":
            _book(rows, capture, event, "ws_snapshot")
        elif kind == "price_change":
            _price_change(rows, capture, event)
        elif kind == "last_trade_price":
            _ws_trade(rows, capture, event)
        elif kind == "best_bid_ask":
            _best(rows, capture, event)


def _price_change(rows, capture, event: dict) -> None:
    ts = _epoch_ns(event.get("timestamp"))
    condition = event.get("market") or event.get("condition_id") or event.get("conditionId")
    changes = event.get("price_changes") or event.get("priceChanges") or []
    oid = _obs(
        rows, capture, "book_update", condition=condition, source_ns=ts, source_kind="book_timestamp",
        flags=["level_change"],
        extra=[len(changes), (changes[0].get("asset_id") or changes[0].get("assetId")) if changes else None],
    )
    levels = []
    for change in changes:
        side = "bid" if change.get("side") == "BUY" else "ask" if change.get("side") == "SELL" else change.get("side")
        levels.append({"side": side, "price": _dec(change.get("price")), "quantity": _dec(change.get("size"))})
    rows["book_events"].append({
        "observation_id": oid,
        "event_type": "price_change",
        "token_id": None,
        "condition_id": condition,
        "book_hash": None,
        "n_bids": sum(1 for level in levels if level["side"] == "bid"),
        "n_asks": sum(1 for level in levels if level["side"] == "ask"),
        "best_bid": _dec((changes[0] or {}).get("best_bid") or (changes[0] or {}).get("bestBid")) if changes else None,
        "best_ask": _dec((changes[0] or {}).get("best_ask") or (changes[0] or {}).get("bestAsk")) if changes else None,
        "tick_size": None,
        "min_order_size": None,
        "last_trade_price": None,
        "neg_risk": None,
        "levels": levels[:LEVEL_CAP * 2],
    })


def _ws_trade(rows, capture, event: dict) -> None:
    ts = _epoch_ns(event.get("timestamp"))
    token = event.get("asset_id") or event.get("assetId")
    condition = event.get("market") or event.get("condition_id")
    oid = _obs(
        rows, capture, "trade", condition=condition, token=token, source_ns=ts,
        source_kind="ws_trade_timestamp", flags=["live_print"],
    )
    rows["trades"].append({
        "observation_id": oid,
        "transaction_hash": event.get("transaction_hash") or event.get("transactionHash"),
        "proxy_wallet": None,
        "side": event.get("side"),
        "token_id": _token(token),
        "condition_id": condition,
        "outcome": None,
        "outcome_index": None,
        "price": _dec(event.get("price")),
        "size": _dec(event.get("size")),
        "taker_only_request": None,
    })
    fee = event.get("fee_rate_bps") or event.get("feeRateBps")
    if fee is not None:
        _quote_row(rows, capture, "fee_rate_bps", condition, token, fee, source_ns=ts, source_kind="ws_trade_timestamp")


def _best(rows, capture, event: dict) -> None:
    ts = _epoch_ns(event.get("timestamp"))
    token = event.get("asset_id") or event.get("assetId")
    condition = event.get("market") or event.get("condition_id")
    _quote_row(rows, capture, "best_bid", condition, token, event.get("best_bid") or event.get("bestBid"),
               source_ns=ts, source_kind="book_timestamp")
    _quote_row(rows, capture, "best_ask", condition, token, event.get("best_ask") or event.get("bestAsk"),
               source_ns=ts, source_kind="book_timestamp")
    spread = event.get("spread")
    if spread is not None:
        _quote_row(rows, capture, "spread", condition, token, spread, source_ns=ts, source_kind="book_timestamp")


def _quote_row(rows, capture, metric, condition, token, value, *, detail=None, source_ns=None, source_kind=None, flags=None) -> None:
    oid = _obs(
        rows, capture, "quote", condition=condition, token=token,
        source_ns=source_ns, source_kind=source_kind, flags=flags,
        extra=[metric, str(value)],
    )
    rows["quotes"].append({
        "observation_id": oid,
        "metric": metric,
        "token_id": _token(token),
        "value": _dec(value),
        "detail": detail,
    })


def _levels(raw, side: str) -> list[tuple[str, Decimal, Decimal]]:
    levels = []
    for level in raw or []:
        price, qty = _dec(level.get("price")), _dec(level.get("size"))
        if price is not None and qty is not None:
            levels.append((side, price, qty))
    return levels


def _top(bids, asks) -> list[tuple[str, Decimal, Decimal]]:
    best_bids = sorted(bids, key=lambda level: level[1], reverse=True)[:LEVEL_CAP]
    best_asks = sorted(asks, key=lambda level: level[1])[:LEVEL_CAP]
    return best_bids + best_asks


def _holder_rows(data) -> list[dict]:
    """Holders may be a flat list or one object per token with a holders array."""
    rows = []
    for item in data or []:
        if isinstance(item, dict) and isinstance(item.get("holders"), list):
            for holder in item["holders"]:
                rows.append({**holder, "token_id": holder.get("token_id") or item.get("token") or item.get("token_id")})
        elif isinstance(item, dict):
            rows.append(item)
    return rows


def _as_list(body) -> list:
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        return [body]
    return []


def _json_list(value) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.startswith("["):
        return json.loads(value)
    return []


def _first_event(market: dict) -> dict:
    events = market.get("events") or []
    return events[0] if events else {}


def _tag_labels(tags) -> list[str]:
    labels = []
    for tag in tags or []:
        if isinstance(tag, dict):
            labels.append(tag.get("label") or tag.get("slug") or "")
        else:
            labels.append(str(tag))
    return labels


def _first_number(body: dict):
    for key in ("price", "spread", "mid", "midpoint", "minimum_tick_size", "tick_size", "base_fee"):
        if body.get(key) is not None:
            return body[key]
    return None


def _token(value) -> str | None:
    if value is None or value == "":
        return None
    return str(value)


def _text(value) -> str | None:
    if value is None:
        return None
    return str(value)


def _dec(value):
    if value is None or value == "":
        return None
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _epoch_ns(value) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, str) and not value.lstrip("-").isdigit():
        return _time_ns(value)
    number = int(value)
    if number == 0:
        return None
    if abs(number) < 10**11:
        return number * 1_000_000_000
    if abs(number) < 10**14:
        return number * 1_000_000
    return number


def _time_ns(value, end_of_utc_day: bool = False) -> int | None:
    """Parse ISO-8601. A snapshot date uses the next UTC midnight, the API's day cut."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, Decimal)) or (isinstance(value, str) and value.lstrip("-").isdigit()):
        return _epoch_ns(value)
    text = str(value).replace("Z", "+00:00")
    date_only = len(text) == 10
    if date_only:
        text += "T00:00:00+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if date_only and end_of_utc_day:
        parsed += timedelta(days=1)
    return int(parsed.timestamp() * 1_000_000_000)


def _bool_param(value):
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return value


def _oid(*parts) -> str:
    blob = json.dumps(parts, default=str, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()
