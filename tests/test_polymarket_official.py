"""Offline tests for the read-only Polymarket official-API sample."""
import json
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from polymarket.official import PublicClient
from polymarket.official_export import normalize, publish

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "32338220190071351435772801779725302244575775216413325951443816017994629993401"
CONDITION = "0x" + "ab" * 32


class _Response:
    def __init__(self, status, body, headers=None):
        self.status_code = status
        self.headers = headers or {}
        self.url = "https://data-api.polymarket.com/v2/trades"
        self.text = body if isinstance(body, str) else json.dumps(body)


class _Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.headers = {}

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        return self.responses.pop(0)


def _capture(provider, endpoint, body, received=1_700_000_000_000_000_000, params=None):
    return {
        "provider": provider,
        "endpoint": endpoint,
        "params": params or {},
        "received_at_ns": received,
        "status": 200,
        "headers": {},
        "body": body,
    }


def _sample():
    market = {
        "id": "559651",
        "conditionId": CONDITION,
        "question": "Example question?",
        "slug": "example",
        "description": "Resolves Yes if the example happens.",
        "resolutionSource": "https://example.test/rules",
        "outcomes": "[\"Yes\", \"No\"]",
        "clobTokenIds": json.dumps([TOKEN, "99"]),
        "updatedAt": "2026-12-06T21:44:17.230566Z",
        "createdAt": "2025-07-03T20:25:56Z",
        "startDate": "2025-07-03T20:37:00Z",
        "endDate": "2027-01-01T04:59:00Z",
        "feesEnabled": True,
        "feeType": "politics_fees",
        "feeSchedule": {"exponent": 1, "rate": 0.01, "takerOnly": True, "rebateRate": 0.25},
        "liquidityNum": "332103.33941",
        "volumeNum": "10.5",
        "volume24hr": "1",
        "spread": "0.001",
        "bestBid": "0.012",
        "bestAsk": "0.013",
        "orderPriceMinTickSize": "0.001",
        "orderMinSize": "5",
        "active": True,
        "closed": False,
        "acceptingOrders": True,
        "events": [{"id": "30828", "title": "Example"}],
    }
    bids = [{"price": f"0.{i:02d}", "size": "10"} for i in range(1, 9)]
    return [
        _capture("gamma", "/markets", [market]),
        _capture("gamma", "/events/30828", {
            "id": "30828", "title": "Example", "slug": "example", "category": "Politics",
            "tags": [{"label": "Politics"}, {"label": "World"}],
            "description": "Event rules.", "updatedAt": "2026-12-06T00:00:00Z",
        }),
        _capture("gamma", "/tags", [{"id": "1", "label": "Politics", "slug": "politics"}]),
        _capture("data_v2", "/v2/trades", {
            "data": [
                {"proxy_wallet": "0xabc", "side": "BUY", "token_id": TOKEN, "condition_id": CONDITION,
                 "size": "1.5", "price": "0.42", "timestamp": 1700000000, "outcome": "Yes",
                 "outcome_index": 0, "transaction_hash": "0x1"},
                {"proxy_wallet": "0xdef", "side": "SELL", "token_id": TOKEN, "condition_id": CONDITION,
                 "size": "2", "price": "0.42", "timestamp": 1700000000, "outcome": "Yes",
                 "outcome_index": 0, "transaction_hash": "0x2"},
            ],
            "pagination": {"limit": 2, "offset": 0, "has_more": True, "next_cursor": "cursor"},
        }, params={"limit": 2, "taker_only": "false"}),
        _capture("data_v2", "/v2/prices-history", {
            "data": [{"timestamp": 1668988800, "price": "0.5", "resolution_seconds": 43200}],
            "pagination": {"has_more": False, "next_cursor": None, "limit": 3, "offset": 0},
        }, params={"token_id": TOKEN, "bucket_seconds": 43200}),
        _capture("data_v2", "/v2/positions/snapshot", {
            "data": [{
                "asset": TOKEN, "condition_id": CONDITION, "outcome": "Yes", "size": "4",
                "avg_price": "0.4", "price": "0.5", "price_source": "mark",
            }],
            "pagination": {"has_more": False, "next_cursor": None, "limit": 1, "offset": 0},
        }, params={"user": "0xabc", "date": "2024-01-01"}),
        _capture("clob", "/book", {
            "market": CONDITION, "asset_id": TOKEN, "timestamp": "1700000000123",
            "hash": "0xbook", "bids": bids, "asks": [{"price": "0.90", "size": "3"}],
            "tick_size": "0.01", "min_order_size": "5", "neg_risk": False, "last_trade_price": "0.40",
        }, params={"token_id": TOKEN}),
        _capture("clob", "/fee-rate", {"base_fee": 1000}, params={"token_id": TOKEN}),
        _capture("clob_ws", "ws/market", {
            "event_type": "price_change", "market": CONDITION, "timestamp": "1700000002000",
            "price_changes": [{
                "asset_id": TOKEN, "price": "0.41", "size": "8", "side": "BUY",
                "best_bid": "0.41", "best_ask": "0.43",
            }],
        }),
    ]


def test_client_is_get_only_and_walks_cursors():
    names = [name for name in dir(PublicClient) if not name.startswith("_")]
    assert "post" not in names and "put" not in names and "delete" not in names
    assert not any("order" in name for name in names)
    session = _Session([
        _Response(429, {"error": "slow"}, {"Retry-After": "0"}),
        _Response(200, {"data": [{"timestamp": 1}], "pagination": {"has_more": True, "next_cursor": "abc", "limit": 1, "offset": 0}}),
        _Response(200, {"data": [{"timestamp": 2}], "pagination": {"has_more": False, "next_cursor": None, "limit": 1, "offset": 1}}),
    ])
    client = PublicClient(min_interval=0, session=session)
    pages = list(client.data_pages("/v2/trades", limit=1, max_pages=5))
    assert len(pages) == 2
    assert session.calls[1][1]["limit"] == 1
    assert session.calls[2][1]["cursor"] == "abc"
    assert "limit" not in session.calls[2][1]
    assert all(call[0].endswith("/v2/trades") for call in session.calls)


def test_rows_keep_source_and_receipt_timestamps(tmp_path):
    rows = normalize(_sample())
    observations = rows["observations"]
    assert observations
    assert all(row["received_at_ns"] == 1_700_000_000_000_000_000 for row in observations)
    trades = [row for row in observations if row["observation_type"] == "trade"]
    assert len(trades) == 2
    assert len({row["observation_id"] for row in trades}) == 2
    assert all(row["source_ts_ns"] == 1_700_000_000_000_000_000 for row in trades)
    assert all(row["source_ts_kind"] == "block_timestamp" for row in trades)
    assert rows["trades"][0]["taker_only_request"] is False
    assert "taker_side_only" not in trades[0]["quality_flags"]
    assert rows["trades"][0]["token_id"] == TOKEN
    market = rows["markets"][0]
    assert market["description"].startswith("Resolves Yes")
    assert json.loads(market["outcomes"]) == ["Yes", "No"]
    assert json.loads(market["token_ids"])[0] == TOKEN
    assert market["fee_rate"] == Decimal("0.01")
    assert rows["events"][0]["category"] == "Politics"
    book = rows["book_events"][0]
    assert book["n_bids"] == 8 and book["n_asks"] == 1
    assert len(book["levels"]) == 6
    book_obs = next(row for row in observations if row["observation_type"] == "book_snapshot")
    assert "book_levels_truncated" in book_obs["quality_flags"]
    assert book_obs["source_ts_ns"] == 1_700_000_000_123_000_000
    fee = next(row for row in observations if row["observation_id"] == rows["quotes"][0]["observation_id"])
    assert fee["source_ts_ns"] is None and "missing_source_ts" in fee["quality_flags"]
    snapshot = next(row for row in observations if row["observation_type"] == "position_snapshot")
    assert snapshot["source_ts_kind"] == "snapshot_day_end"
    assert snapshot["source_ts_ns"] == 1_704_153_600_000_000_000  # 2024-01-02T00:00:00Z

    out = publish(_sample(), tmp_path / "v1")
    with pytest.raises(FileExistsError):
        publish(_sample(), out)
    with duckdb.connect() as db:
        manifest = json.loads((out / "manifest.json").read_text())
        for name, spec in manifest["tables"].items():
            db.read_parquet(str(out / spec["path"])).create_view(name)
            assert db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] == spec["rows"]
        missing = db.execute("SELECT count(*) FROM observations WHERE received_at_ns IS NULL").fetchone()[0]
        assert missing == 0
        stored = db.execute("SELECT token_id FROM trades LIMIT 1").fetchone()[0]
        assert stored == TOKEN
        for query in db.extract_statements((ROOT / "docs/polymarket-official.sql").read_text()):
            db.execute(query).fetchall()


def test_default_trade_request_is_marked_taker_side_only():
    rows = normalize([_capture("data_v2", "/v2/trades", {
        "data": [{
            "proxy_wallet": "0xabc", "side": "BUY", "token_id": TOKEN, "condition_id": CONDITION,
            "size": "1", "price": "0.2", "timestamp": 1700000001, "outcome": "Yes",
            "outcome_index": 0, "transaction_hash": "0x3",
        }],
        "pagination": {"has_more": False, "next_cursor": None, "limit": 1, "offset": 0},
    })])
    assert rows["trades"][0]["taker_only_request"] is True
    assert "taker_side_only" in rows["observations"][0]["quality_flags"]
