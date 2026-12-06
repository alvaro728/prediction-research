from decimal import Decimal
import json

import duckdb
import pytest

from marketdata.export_e1 import file_sha
from polymarket import public_api as api
from polymarket.public_export import Capture


CONDITION = "0x" + "a" * 64
TOKEN = "9" * 76
RECEIVED = 1_800_000_000_123_456_789


class Response:
    def __init__(self, payload, status=200, headers=None):
        self.body = json.dumps(payload).encode()
        self.status_code = status
        self.headers = headers or {}

    def iter_content(self, _size):
        yield self.body

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        pass


class Session:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return next(self.responses)


def page(rows, cursor, has_more=None):
    return Response({
        "data": rows, "pagination": {
            "has_more": cursor is not None if has_more is None else has_more, "next_cursor": cursor,
        },
    })


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(api.time, "sleep", lambda _: None)


def test_v2_pagination_walks_empty_page_carries_filters_and_caps():
    capture = Capture()
    session = Session(page([], "first"), page([{"price": 1}], "second"))
    client = api.PublicAPI(session, capture)
    filters = {"condition": CONDITION, "taker_only": "true"}
    assert len(client.pages("sample", api.DATA, "/v2/trades", filters, 5, 2)) == 1
    assert [call[1]["params"] for call in session.calls] == [
        {**filters, "limit": 5}, {**filters, "cursor": "first"},
    ]
    assert capture.samples["sample"] == {"pages": 2, "returned_rows": 1, "stop": "page_budget"}
    assert capture.frames[0]["sha256"]


def test_gamma_pagination_preserves_limit():
    capture = Capture()
    session = Session(Response({"markets": [{}], "next_cursor": "x"}), Response({"markets": []}))
    api.PublicAPI(session, capture).pages("gamma", api.GAMMA, "/markets/keyset", {"closed": "false"}, 2, 3)
    assert session.calls[1][1]["params"] == {"closed": "false", "limit": 2, "after_cursor": "x"}
    assert capture.samples["gamma"]["stop"] == "end_of_feed"


@pytest.mark.parametrize(("pages", "reason"), [
    ([page([], "x"), page([], "x")], "repeated_cursor"),
    ([page([], "x", False)], "inconsistent_cursor"),
])
def test_bad_cursors_stay_visible(pages, reason):
    capture = Capture()
    api.PublicAPI(Session(*pages), capture).pages("feed", api.DATA, "/v2/trades", {}, 5, 3)
    assert capture.samples["feed"]["stop"] == reason
    assert capture.issues[-1]["reason"] == reason


def test_rate_limits_retry_or_suspend_the_host():
    capture = Capture()
    response = Response({}, status=429, headers={"Retry-After": "0"})
    long = Response({}, status=429, headers={"Retry-After": "60"})
    session = Session(response, Response({"ok": True}), long)
    client = api.PublicAPI(session, capture)
    assert client.get("trade", api.DATA, "/v2/trades")[1] == {"ok": True}
    assert client.get("price", api.DATA, "/v2/prices-history")[1] is None
    assert client.get("wallet", api.DATA, "/v2/positions") == (None, None)
    assert [frame["status"] for frame in capture.frames] == [429, 200, 429]
    assert [issue["reason"] for issue in capture.issues] == ["http_429", "rate_limit_cooldown"]
    assert all(not kwargs["allow_redirects"] for _, kwargs in session.calls)


def test_body_limit_retains_raw_prefix(monkeypatch):
    monkeypatch.setattr(api, "BODY_LIMIT", 8)
    capture = Capture()
    client = api.PublicAPI(Session(Response({"large": "response body"})), capture)
    frame, payload = client.get("sample", api.DATA, "/v2/status")
    assert payload is None and frame["raw_bytes"] == b'{"large"'
    assert frame["error"] == "body_or_time_budget"


def test_realistic_ws_shapes_preserve_absolute_size_and_provenance(tmp_path):
    capture = Capture()
    known = set()
    change = {
        "event_type": "price_change", "market": CONDITION, "timestamp": "1796000000123",
        "price_changes": [
            {"asset_id": TOKEN, "side": "BUY", "price": "0.500000000000000001",
             "size": "0", "best_bid": "0.49", "best_ask": "0.60", "hash": "level-hash"},
            {"asset_id": "2", "side": "SELL", "price": "0.5", "size": "1"},
        ],
    }
    snapshot = {
        "event_type": "book", "asset_id": TOKEN, "market": CONDITION, "timestamp": "1796000000124",
        "bids": [{"price": "0.49", "size": "1"}, {"price": "0.44", "size": "2"}],
        "asks": [{"price": "0.61", "size": "12"}, {"price": "0.60", "size": "3"}],
    }
    for record in (change, snapshot, change):
        frame = capture.raw("websocket", api.WS, {}, json.dumps(record).encode(), RECEIVED)
        capture.ws_event(frame, record, CONDITION, [TOKEN], "connection", known)
    assert known == {TOKEN}
    capture.write(tmp_path / "dataset")
    manifest = json.loads((tmp_path / "dataset" / "manifest.json").read_text())
    for name, entry in manifest["tables"].items():
        assert file_sha(tmp_path / "dataset" / name) == entry["sha256"]
    with duckdb.connect() as db:
        for table in ("observations", "books", "raw"):
            db.read_parquet(str(tmp_path / "dataset" / f"{table}.parquet")).create_view(table)
        rows = db.execute("""SELECT source_ts_ns, observations.received_at_ns, source_seq, best_bid,
                                levels[1].price, levels[1].size, quality_flags
                             FROM observations JOIN books USING(observation_id) JOIN raw USING(raw_id)
                             ORDER BY ingest_ordinal
                          """).fetchall()
    assert rows[0][:6] == (1_796_000_000_123_000_000, RECEIVED, None, Decimal("0.49"),
                           Decimal("0.500000000000000001"), Decimal("0"))
    assert "before_initial_snapshot" in rows[0][6]
    assert "before_initial_snapshot" not in rows[2][6]
    assert "repeated_payload_across_frames" in rows[2][6]


def test_bad_decimal_does_not_prevent_next_observation_and_no_settlement_inference():
    capture = Capture()
    frame = capture.raw("resolution", api.DATA + "/v2/resolutions", {}, b"test", RECEIVED)
    assert not capture.add("trades", frame, {"condition_id": CONDITION, "price": "0.0000000000000000001"})
    assert capture.add("resolutions", frame, {
        "condition_id": CONDITION, "status": "resolved", "price": "1000000000000000000",
        "last_update_timestamp": "1730902492",
    })
    assert capture.tables["resolutions"][0]["payouts"] is None
    assert capture.tables["resolutions"][0]["oracle_price_raw"] == "1000000000000000000"
    assert capture.observations[0]["source_ts_kind"] == "resolution_last_update"
    assert "missing_official_payouts" in capture.observations[0]["quality_flags"]


def test_chart_boundary_and_positions_snapshot_use_explicit_time_semantics():
    capture = Capture()
    frame = capture.raw("prices", api.DATA + "/v2/prices-history", {"start": 10, "end": 20}, b"test", RECEIVED)
    assert capture.add("prices", frame, {"price": Decimal("1"), "timestamp": 20, "resolution_seconds": 0},
                       condition=CONDITION, token=TOKEN)
    assert capture.observations[0]["quality_flags"] == ["outside_requested_window"]
    frame = capture.raw("positions", api.DATA + "/v2/positions", {}, b"test", RECEIVED)
    assert capture.add("positions", frame, {
        "condition_id": CONDITION, "token_id": TOKEN, "current_size": 3, "last_event_at": 44, "status": "OPEN",
    }, wallet="0x" + "b" * 40)
    assert capture.observations[1]["source_ts_ns"] is None
    assert capture.tables["positions"][0]["last_event_at_ns"] == 44_000_000_000


def test_shared_envelope_and_wallet_research_flags(tmp_path):
    from marketdata.schema import SCHEMA_VERSION, TABLES

    capture = Capture()
    frame = capture.raw("wallet_positions", api.DATA + "/v2/positions", {}, b"test", RECEIVED)
    assert capture.add("positions", frame, {
        "condition_id": CONDITION,
        "token_id": TOKEN,
        "event_id": "42",
        "last_event_at": 44,
        "current_size": 3,
        "status": "CLOSED",
    }, wallet="0x" + "b" * 40, wallet_from_recent_trade=True)
    capture.write(tmp_path / "capture")
    manifest = json.loads((tmp_path / "capture" / "manifest.json").read_text())
    assert manifest["observation_schema_version"] == SCHEMA_VERSION
    with duckdb.connect() as db:
        envelope = db.read_parquet(str(tmp_path / "capture" / "observations.parquet"))
        assert set(TABLES["observations"]) <= set(envelope.columns)
        assert envelope.project(
            "schema_version, native_event_id, source_ts_ns, received_at_ns, available_at_ns"
        ).fetchone() == (SCHEMA_VERSION, "42", None, RECEIVED, None)
    assert {"current_wallet_snapshot", "wallet_selected_from_recent_trade"} <= set(
        capture.observations[0]["quality_flags"]
    )


def test_resolution_validates_condition_and_payout_vector_without_substitution():
    capture = Capture()
    frame = capture.raw("resolution", api.DATA + "/v2/resolutions", {}, b"test", RECEIVED)
    record = {"status": "resolved", "condition_id": CONDITION, "payouts": ["0.5", "0.5"]}
    assert not capture.add("resolutions", frame, record, condition="0x" + "b" * 64, outcome_count=2)
    assert capture.add("resolutions", frame, record, condition=CONDITION, outcome_count=2)
    assert capture.tables["resolutions"][0]["payouts"] == [Decimal("0.5"), Decimal("0.5")]
    assert "invalid_official_payout_vector" not in capture.observations[0]["quality_flags"]
    assert capture.add("resolutions", frame, {**record, "payouts": ["1"]}, condition=CONDITION, outcome_count=2)
    assert "invalid_official_payout_vector" in capture.observations[1]["quality_flags"]


def test_rest_book_rejects_mismatched_outcome_token():
    capture = Capture()
    frame = capture.raw("rest_book", api.CLOB + "/book", {}, b"test", RECEIVED)
    assert not capture.add("books", frame, {
        "market": CONDITION, "asset_id": "2", "asks": [], "bids": [],
    }, condition=CONDITION, token=TOKEN)
    assert capture.issues[0]["reason"] == "invalid_books:ValueError"
