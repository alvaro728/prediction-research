"""Bounded live sample of Polymarket's public APIs.

Writes a git-ignored JSONL capture and a Parquet version directory. Sample sizes
are fixed and small. Nothing here places an order or reads a key.

    python -m polymarket.official_poc --out data/polymarket/official
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from polymarket.official import CLOB, DATA, GAMMA, PublicClient, PolymarketReadError
from polymarket.official_export import publish

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    parser = argparse.ArgumentParser(description="Read-only Polymarket official API sample")
    parser.add_argument("--out", type=Path, default=ROOT / "data/polymarket/official")
    parser.add_argument("--ws-seconds", type=float, default=8.0)
    args = parser.parse_args()
    client = PublicClient()
    captures, notes = collect(client, ws_seconds=args.ws_seconds)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    version = args.out / stamp
    version.mkdir(parents=True, exist_ok=True)
    _write_jsonl(version / "capture.jsonl", captures)
    publish(captures, version / "parquet")
    summary = summarize(captures, notes)
    (version / "summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
    print(json.dumps(summary, indent=2, default=str))


def collect(client: PublicClient, ws_seconds: float = 8.0) -> tuple[list[dict], dict]:
    captures: list[dict] = []
    notes: dict = {"errors": [], "pagination": {}, "comparisons": {}}

    def take(base, path, **params):
        try:
            page = client.get(base, path, **params)
        except PolymarketReadError as exc:
            notes["errors"].append({"endpoint": path, "error": str(exc)[:300]})
            return None
        page["capture_id"] = f"{page['provider']}{path}:{len(captures)}"
        captures.append(page)
        return page

    active = take(GAMMA, "/markets", closed="false", active="true", limit=2, offset=0)
    second = take(GAMMA, "/markets", closed="false", active="true", limit=2, offset=2)
    oldest = take(GAMMA, "/markets", closed="true", limit=1, order="startDate", ascending="true")
    take(GAMMA, "/tags", limit=8)
    market = _first(active)
    oldest_market = _first(oldest)
    if market:
        take(GAMMA, f"/markets/{market.get('id')}")
        event_id = (_first_event(market) or {}).get("id")
        if event_id:
            take(GAMMA, f"/events/{event_id}")
    notes["pagination"]["gamma_offset"] = {
        "page1_ids": _ids(active),
        "page2_ids": _ids(second),
        "overlap": sorted(set(_ids(active)) & set(_ids(second))),
    }

    trade_pages = []
    try:
        for page in client.data_pages("/v2/trades", limit=2, max_pages=2):
            page["capture_id"] = f"data_v2/v2/trades:{len(captures)}"
            captures.append(page)
            trade_pages.append(page)
    except PolymarketReadError as exc:
        notes["errors"].append({"endpoint": "/v2/trades", "error": str(exc)[:300]})
    notes["pagination"]["trades_cursor"] = _cursor_note(trade_pages)

    take(DATA, "/v2/trades", limit=2, start=1609459200)
    condition = (market or {}).get("conditionId")
    token = _yes_token(market)
    if condition:
        both = take(DATA, "/v2/trades", condition=condition, limit=2, taker_only="false")
        default = take(DATA, "/v2/trades", condition=condition, limit=1)
        notes["comparisons"]["taker_only"] = {
            "both_sides_hashes": _trade_hashes(both),
            "default_hashes": _trade_hashes(default),
            "both_sides_keys": sorted(_first_trade(both).keys()) if _first_trade(both) else [],
        }
    old_condition = (oldest_market or {}).get("conditionId")
    if old_condition:
        take(DATA, "/v2/trades", condition=old_condition, limit=2, taker_only="false")
        take(DATA, "/v2/resolutions", condition=old_condition)
    wallet = _wallet(trade_pages)
    if wallet:
        take(DATA, "/v2/trades", user=wallet, start=1, limit=2, taker_only="false")
        take(DATA, "/v2/activity", user=wallet, start=1, sort_direction="ASC", limit=2)
        take(DATA, "/v2/positions", user=wallet, limit=2)
        take(DATA, "/v2/value", user=wallet)
        yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
        take(DATA, "/v2/positions/snapshot", user=wallet, date=yesterday, limit=1)
        take(DATA, "/v2/positions/snapshot", user=wallet, date="2023-01-01", limit=1)
        notes["wallet_sample"] = _truncate(wallet)
    if condition:
        take(DATA, "/v2/holders", condition=condition, limit=2)
        take(DATA, "/v2/oi", condition=condition)
        take(DATA, "/v2/resolutions", condition=condition)
    if token:
        take(DATA, "/v2/prices-history", token_id=token, interval="max", bucket_seconds=43200, limit=3)
        take(DATA, "/v2/prices-history", token_id=token, interval="1h", bucket_seconds=60, limit=5)
        start = int((datetime.now(timezone.utc) - timedelta(days=30)).timestamp())
        take(DATA, "/v2/prices-history", token_id=token, start=start, end=start + 3600, bucket_seconds=60, limit=5)
    old_token = _yes_token(oldest_market)
    if old_token:
        take(DATA, "/v2/prices-history", token_id=old_token, interval="max", bucket_seconds=43200, limit=3)
    notes["history_windows"] = []
    for label, start, end in (
        ("2022-11", "2022-11-21T00:00:00Z", "2022-11-28T00:00:00Z"),
        ("2023-11", "2023-11-01T00:00:00Z", "2023-11-08T00:00:00Z"),
        ("2024-01", "2024-01-02T00:00:00Z", "2024-01-09T00:00:00Z"),
    ):
        page = take(
            GAMMA, "/markets", closed="true", limit=1, order="startDate", ascending="true",
            start_date_min=start, start_date_max=end,
        )
        window_market = _first(page)
        trade_page = price_page = None
        if window_market and window_market.get("conditionId"):
            trade_page = take(
                DATA, "/v2/trades", condition=window_market["conditionId"], limit=1, taker_only="false",
            )
        window_token = _yes_token(window_market)
        if window_token:
            price_page = take(
                DATA, "/v2/prices-history", token_id=window_token, interval="max",
                bucket_seconds=43200, limit=2,
            )
        notes["history_windows"].append({
            "label": label,
            "gamma_ok": window_market is not None,
            "id": (window_market or {}).get("id"),
            "startDate": (window_market or {}).get("startDate"),
            "question": ((window_market or {}).get("question") or "")[:80],
            "trades": _span_labeled(trade_page) if trade_page else None,
            "prices": _price_span(price_page) if price_page else None,
        })
    take(DATA, "/v2/status")

    if token:
        for path, params in (
            ("/book", {"token_id": token}),
            ("/fee-rate", {"token_id": token}),
            ("/spread", {"token_id": token}),
            ("/tick-size", {"token_id": token}),
            ("/midpoint", {"token_id": token}),
            ("/price", {"token_id": token, "side": "BUY"}),
            ("/prices-history", {"market": token, "interval": "1h", "fidelity": 60}),
        ):
            take(CLOB, path, **params)
        try:
            frames = client.sample_market_ws(token, seconds=ws_seconds, max_messages=6)
        except Exception as exc:  # noqa: BLE001 — record the socket failure, keep the REST sample
            notes["errors"].append({"endpoint": "ws/market", "error": f"{type(exc).__name__}: {exc}"[:300]})
            frames = []
        for frame in frames:
            if frame.get("kind") != "message":
                notes.setdefault("ws_control", []).append(frame.get("kind"))
                continue
            captures.append({
                "capture_id": f"clob_ws:{len(captures)}",
                "provider": "clob_ws",
                "endpoint": "ws/market",
                "params": {"token_id": token},
                "status": 200,
                "received_at_ns": frame["received_at_ns"],
                "headers": {},
                "body": frame["body"],
            })
        notes["ws_event_types"] = [_event_type(frame.get("body")) for frame in frames if frame.get("kind") == "message"]
    notes["rate_headers"] = _rate_headers(captures)
    return captures, notes


def summarize(captures: list[dict], notes: dict) -> dict:
    def rows(endpoint, provider=None):
        found = []
        for capture in captures:
            if capture.get("endpoint") != endpoint:
                continue
            if provider and capture.get("provider") != provider:
                continue
            found.append(capture)
        return found

    def trade_span(capture):
        data = ((capture or {}).get("body") or {}).get("data") or []
        stamps = [item.get("timestamp") for item in data if item.get("timestamp") is not None]
        return {"n": len(data), "min": min(stamps) if stamps else None, "max": max(stamps) if stamps else None,
                "min_iso": _iso(min(stamps) if stamps else None), "max_iso": _iso(max(stamps) if stamps else None)}

    trade_sets = rows("/v2/trades")
    prices = rows("/v2/prices-history")
    price_spans = [_price_span(page) for page in prices]
    books = [c for c in captures if c.get("endpoint") == "/book"]
    book = books[0]["body"] if books else {}
    return {
        "n_captures": len(captures),
        "n_http_errors": len(notes.get("errors") or []),
        "errors": notes.get("errors") or [],
        "gamma_oldest": _market_brief(_earliest_market(captures)),
        "history_windows": notes.get("history_windows") or [],
        "activity": [_span_labeled(page) for page in rows("/v2/activity")],
        "gamma_active": [_market_brief(item) for item in _markets(rows("/markets")[0] if rows("/markets") else None)],
        "pagination": notes.get("pagination"),
        "trades": {
            "cursor_pages": [_span_labeled(page) for page in trade_sets[:2]],
            "with_old_start": trade_span(trade_sets[2]) if len(trade_sets) > 2 else None,
            "by_shape": [_span_labeled(page) for page in trade_sets],
        },
        "prices": price_spans,
        "clob_prices_n": _clob_price_n(rows("/prices-history", "clob")),
        "book": {
            "n_bids": len((book or {}).get("bids") or []),
            "n_asks": len((book or {}).get("asks") or []),
            "timestamp": (book or {}).get("timestamp"),
            "keys": sorted((book or {}).keys()),
        },
        "ws_event_types": notes.get("ws_event_types") or [],
        "fees": _fee_brief(captures),
        "rate_headers": notes.get("rate_headers") or [],
        "wallet_sample": notes.get("wallet_sample"),
        "comparisons": notes.get("comparisons"),
        "endpoints": sorted({c.get("endpoint") for c in captures}),
    }


def _span_labeled(page):
    params = page.get("params") or {}
    data = (page.get("body") or {}).get("data") or []
    stamps = [item.get("timestamp") for item in data if isinstance(item, dict) and item.get("timestamp") is not None]
    return {
        "params": {k: v for k, v in params.items() if k != "cursor"},
        "n": len(data),
        "min_iso": _iso(min(stamps) if stamps else None),
        "max_iso": _iso(max(stamps) if stamps else None),
        "has_more": ((page.get("body") or {}).get("pagination") or {}).get("has_more"),
    }


def _price_span(page):
    data = (page.get("body") or {}).get("data") or []
    stamps = [item.get("timestamp") for item in data if isinstance(item, dict)]
    resolutions = sorted({item.get("resolution_seconds") for item in data if isinstance(item, dict)})
    return {
        "params": page.get("params"),
        "n": len(data),
        "min_iso": _iso(min(stamps) if stamps else None),
        "max_iso": _iso(max(stamps) if stamps else None),
        "resolution_seconds": resolutions,
        "has_more": ((page.get("body") or {}).get("pagination") or {}).get("has_more"),
    }


def _clob_price_n(pages):
    if not pages:
        return None
    history = (pages[0].get("body") or {}).get("history") or []
    stamps = [item.get("t") for item in history if isinstance(item, dict)]
    return {"n": len(history), "min_iso": _iso(min(stamps) if stamps else None), "max_iso": _iso(max(stamps) if stamps else None)}


def _fee_brief(captures):
    brief = {}
    for capture in captures:
        if capture.get("endpoint") == "/fee-rate":
            brief["clob_fee_rate"] = capture.get("body")
        if capture.get("provider") == "gamma" and str(capture.get("endpoint", "")).startswith("/markets/"):
            body = capture.get("body") or {}
            brief["gamma_fee"] = {
                "feesEnabled": body.get("feesEnabled"),
                "feeType": body.get("feeType"),
                "feeSchedule": body.get("feeSchedule"),
                "liquidityNum": body.get("liquidityNum"),
                "spread": body.get("spread"),
                "bestBid": body.get("bestBid"),
                "bestAsk": body.get("bestAsk"),
            }
    return brief


def _cursor_note(pages):
    if not pages:
        return {}
    first = (pages[0].get("body") or {}).get("pagination") or {}
    second = (pages[1].get("body") or {}).get("pagination") if len(pages) > 1 else {}
    return {
        "page1_limit": first.get("limit"),
        "page1_has_more": first.get("has_more"),
        "page1_cursor": bool(first.get("next_cursor")),
        "page2_offset": (second or {}).get("offset"),
        "page2_n": len(((pages[1].get("body") or {}).get("data") or [])) if len(pages) > 1 else 0,
    }


def _rate_headers(captures):
    seen = []
    for capture in captures:
        headers = capture.get("headers") or {}
        if headers and headers not in seen:
            seen.append(headers)
    return seen[:6]


def _earliest_market(captures):
    markets = []
    for capture in captures:
        if capture.get("provider") == "gamma" and capture.get("endpoint") == "/markets":
            markets.extend(_markets(capture))
    dated = [market for market in markets if market.get("startDate")]
    return min(dated, key=lambda market: market["startDate"]) if dated else None


def _markets(page):
    body = (page or {}).get("body")
    return body if isinstance(body, list) else []


def _first(page):
    markets = _markets(page)
    return markets[0] if markets else None


def _ids(page):
    return [item.get("id") for item in _markets(page)]


def _first_event(market):
    events = market.get("events") or []
    return events[0] if events else None


def _yes_token(market):
    if not market:
        return None
    raw = market.get("clobTokenIds")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return None
    if isinstance(raw, list) and raw:
        return str(raw[0])
    return None


def _wallet(pages):
    for page in pages:
        for trade in ((page.get("body") or {}).get("data") or []):
            if trade.get("proxy_wallet"):
                return trade["proxy_wallet"]
    return None


def _trade_hashes(page):
    if not page:
        return []
    return [item.get("transaction_hash") for item in (page.get("body") or {}).get("data") or []]


def _first_trade(page):
    if not page:
        return {}
    data = (page.get("body") or {}).get("data") or []
    return data[0] if data else {}


def _market_brief(market):
    if not market:
        return None
    return {
        "id": market.get("id"),
        "question": (market.get("question") or "")[:80],
        "startDate": market.get("startDate"),
        "createdAt": market.get("createdAt"),
        "has_token": bool(_yes_token(market)),
        "has_description": bool(market.get("description")),
        "resolutionSource": market.get("resolutionSource") or None,
    }


def _event_type(body):
    if isinstance(body, list):
        return [_event_type(item) for item in body]
    if isinstance(body, dict):
        return body.get("event_type") or body.get("type")
    return None


def _iso(stamp):
    if stamp is None:
        return None
    return datetime.fromtimestamp(int(stamp), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _truncate(wallet: str) -> str:
    if len(wallet) < 12:
        return wallet
    return wallet[:6] + "…" + wallet[-4:]


def _write_jsonl(path: Path, captures: list[dict]) -> None:
    with path.open("w") as handle:
        for capture in captures:
            handle.write(json.dumps(capture, default=_default) + "\n")


def _default(value):
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(type(value).__name__)


if __name__ == "__main__":
    main()
