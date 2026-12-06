"""H18 logger: Kalshi books always, FedWatch only with credentials, no order routes."""
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from h18.fedwatch import fetch_fedwatch, fetch_target
from h18.log import execute, main
from h18.outcomes import decision_probabilities, outcome_key, to_bp, to_prob
from prlib.kalshi import KalshiError

NOW = datetime(2026, 12, 6, 14, 30, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[1]


def _market(suffix, strike, subtitle, bid="0.6900", ask="0.7100"):
    return {
        "ticker": f"KXFEDDECISION-26DEC-{suffix}",
        "event_ticker": "KXFEDDECISION-26DEC",
        "title": "December 2026 meeting",
        "yes_sub_title": subtitle,
        "status": "active",
        "close_time": "2026-12-09T18:59:00Z",
        "custom_strike": strike,
        "rules_primary": "Settles on the FOMC statement.",
        "yes_bid_dollars": bid,
        "yes_ask_dollars": ask,
        "yes_bid_size_fp": "100.00",
        "yes_ask_size_fp": "100.00",
        "last_price_dollars": bid,
        "volume_fp": "10",
        "volume_24h_fp": "1",
        "open_interest_fp": "5",
        "price_level_structure": "linear_cent",
    }


DEC_RANGES = [
    {"lowerRt": 350, "upperRt": 375, "probability": 10},
    {"lowerRt": 375, "upperRt": 400, "probability": 70},
    {"lowerRt": 400, "upperRt": 425, "probability": 15},
    {"lowerRt": 425, "upperRt": 450, "probability": 5},
]


class Books:
    """Public-market stand-in. No network."""

    def __init__(self, markets, books, series=None, fail_books=False):
        self._markets = markets
        self._books = books
        self._series = series or {"fee_type": "quadratic_with_maker_fees", "fee_multiplier": 1}
        self.fail_books = fail_books
        self.response_received_at_ns = None

    def markets(self, **_params):
        return iter(self._markets)

    def series(self, _ticker):
        if isinstance(self._series, Exception):
            raise self._series
        return self._series

    def orderbook(self, ticker, depth=None):
        self.response_received_at_ns = 1_765_036_200_000_000_000
        if self.fail_books:
            raise KalshiError("GET /orderbook -> HTTP 500", "http_500")
        return self._books[ticker]


def _two_sided(bid, ask_complement):
    """YES bids at `bid`; NO bids at `ask_complement` so the YES ask is 1 - that price."""
    return {"yes_dollars": [[f"{bid:.4f}", "100"]], "no_dollars": [[f"{ask_complement:.4f}", "80"]]}


def _sample():
    markets = [
        _market("H0", {"Hike": "0"}, "Fed maintains rate", "0.6900", "0.7100"),
        _market("H25", {"Hike": "25"}, "Hike 25bps", "0.4000", "0.4200"),
        _market("C25", {"Cut": "25"}, "Cut 25bps", "0.1000", "0.1200"),
        {
            **_market("H0", {"Hike": "0"}, "Fed maintains rate"),
            "ticker": "KXFEDDECISION-27JAN-H0",
            "event_ticker": "KXFEDDECISION-27JAN",
            "yes_sub_title": "Fed maintains rate",
        },
    ]
    books = {
        "KXFEDDECISION-26DEC-H0": _two_sided(0.69, 0.29),   # yes ask 0.71, mid 0.70
        "KXFEDDECISION-26DEC-H25": _two_sided(0.40, 0.58),  # yes ask 0.42, mid 0.41
        "KXFEDDECISION-26DEC-C25": {"yes_dollars": [], "no_dollars": []},
        "KXFEDDECISION-27JAN-H0": _two_sided(0.10, 0.80),
    }
    return markets, books


def _fred(_url):
    if "DFEDTARU" in _url:
        return 200, "observation_date,DFEDTARU\n2026-12-04,4.00\n2026-12-05,.\n2026-12-06,4.00\n"
    return 200, "observation_date,DFEDTARL\n2026-12-06,3.75\n"


def test_outcomes_and_range_crosswalk():
    assert outcome_key({"Hike": ">25"}) == "hike_gt25"
    assert outcome_key({"Hike": "25"}) == "hike_25"
    assert outcome_key({"Hike": "0"}) == "hold"
    assert outcome_key({"Cut": "25"}) == "cut_25"
    assert outcome_key({"Cut": ">25"}) == "cut_gt25"
    assert outcome_key(None, "Fed maintains rate") == "hold"
    assert to_bp(375) == 375
    assert to_bp("3.75") == 375
    assert to_bp("4.00") == 400
    assert to_bp(4) == 4
    assert to_prob(70) == 0.7
    assert to_prob(0.7) == 0.7
    probs = decision_probabilities(375, 400, [
        {"lower_bp": 350, "upper_bp": 375, "probability": 0.10},
        {"lower_bp": 375, "upper_bp": 400, "probability": 0.70},
        {"lower_bp": 400, "upper_bp": 425, "probability": 0.15},
        {"lower_bp": 425, "upper_bp": 450, "probability": 0.05},
    ])
    assert probs["hold"] == 0.7
    assert probs["hike_25"] == 0.15
    assert probs["hike_gt25"] == 0.05
    assert probs["cut_25"] == 0.10
    assert probs["cut_gt25"] == 0.0
    assert probs["unmatched_probability"] == 0.0
    # A range that spans two buckets is not split.
    wide = decision_probabilities(375, 400, [{"lower_bp": 350, "upper_bp": 400, "probability": 1}])
    assert wide["unmatched_probability"] == 1
    assert wide["hold"] == 0


def test_fred_target_parser_skips_missing_dots():
    target = fetch_target(_fred)
    assert target["available"] is True
    assert target["upper_bp"] == 400
    assert target["lower_bp"] == 375
    assert target["upper_as_of"] == "2026-12-06"


def test_no_credentials_records_gap_and_still_writes_kalshi(tmp_path):
    markets, books = _sample()

    def explode(*_a, **_k):
        raise AssertionError("FedWatch was called without credentials")

    path, code = execute(tmp_path, Books(markets, books), {}, get=explode, post=explode, now=NOW)
    assert code == 0
    doc = json.loads(path.read_text())
    assert doc["schema_version"] == 1
    assert doc["hypothesis"] == "H18"
    assert doc["summary"]["markets"] == 4
    assert doc["summary"]["books_ok"] == 4
    assert doc["fedwatch"]["available"] is False
    assert doc["fedwatch"]["reason"] == "no_credentials"
    assert "401" in doc["fedwatch"]["detail"]
    assert "Atlanta Fed" in doc["fedwatch"]["detail"]
    assert doc["target_range"]["reason"] == "not_requested"
    assert doc["comparison"]["checks"] == []
    assert doc["comparison"]["skipped"] == "fedwatch_unavailable"
    hold = next(m for m in doc["markets"] if m["ticker"].endswith("26DEC-H0"))
    assert hold["outcome"] == "hold"
    assert hold["year_month"] == [2026, 12]
    assert hold["book"]["yes_dollars"][0][0] == "0.6900"
    assert hold["book"]["best_yes_bid"] == pytest.approx(0.69)
    assert hold["book"]["best_yes_ask"] == pytest.approx(0.71)


def test_fedwatch_crosswalk_is_next_meeting_only(tmp_path):
    markets, books = _sample()
    secret = "s3cret-value"
    token = "access-token-value"
    calls = []

    def post(url, headers, data):
        calls.append(("post", url, headers["Authorization"], data))
        return 200, {"access_token": token, "token_type": "bearer", "expires_in": 1800}

    def get(url, headers, params):
        calls.append(("get", url, headers["Authorization"], params))
        assert headers["Authorization"] == f"Bearer {token}"
        if url.endswith("/meetings/future"):
            return 200, {"meetings": [{"meetingDt": "2026-12-09"}, {"meetingDt": "2027-01-27"}]}
        md = (params or {}).get("meetingDt", "")
        if "," in str(md):
            return 400, {"message": "one date"}
        ranges = DEC_RANGES if md == "2026-12-09" else [
            {"lowerRt": "3.75", "upperRt": "4.00", "probability": 0.4},
        ]
        return 200, {"meetingDt": md, "reportingDt": "2026-12-05", "rateRange": ranges,
                     "productCode": ["ZQF7"], "calculationTimestamp": "2026-12-06T01:45:00Z"}

    env = {"CME_FEDWATCH_CLIENT_ID": "API_research", "CME_FEDWATCH_CLIENT_SECRET": secret}
    path, code = execute(
        tmp_path, Books(markets, books), env, get=get, post=post, fred_get=_fred, now=NOW,
    )
    assert code == 0
    text = path.read_text()
    assert secret not in text
    assert token not in text
    assert "Basic " not in text
    doc = json.loads(text)
    assert doc["fedwatch"]["available"] is True
    assert doc["fedwatch"]["coverage"] == "complete"
    assert doc["fedwatch"]["forecast_requests"] == 3  # one 400, then one call per date
    assert [m["meeting_dt"] for m in doc["fedwatch"]["meetings"]] == ["2026-12-09", "2027-01-27"]
    assert doc["target_range"]["lower_bp"] == 375
    probs = doc["comparison"]["decision_probabilities"]
    assert probs["hold"] == 0.7
    tickers = [c["ticker"] for c in doc["comparison"]["checks"]]
    assert tickers == [
        "KXFEDDECISION-26DEC-C25",
        "KXFEDDECISION-26DEC-H0",
        "KXFEDDECISION-26DEC-H25",
    ]
    by = {c["ticker"].split("-")[-1]: c for c in doc["comparison"]["checks"]}
    assert by["H0"]["comparable"] is True
    assert by["H0"]["gap"] == 0
    assert by["H0"]["inside_maker_fee_and_half_spread"] is True
    assert by["H0"]["maker_fee_per_contract"] > 0  # series charges makers
    assert by["H25"]["comparable"] is True
    assert by["H25"]["inside_maker_fee_and_half_spread"] is False
    assert by["H25"]["gap"] > by["H25"]["threshold_maker_fee_and_half_spread"]
    assert by["C25"]["comparable"] is False
    assert "not_two_sided" in by["C25"]["quality_flags"]
    assert calls[0][0] == "post"
    assert calls[0][2].startswith("Basic ")
    assert calls[0][3] == {"grant_type": "client_credentials"}


def test_unauthorized_token_does_not_fail_the_kalshi_snapshot(tmp_path):
    markets, books = _sample()

    def get(_url, _headers, _params):
        return 401, {"errorResponse": {"code": "401", "message": "api key or token is invalid"}}

    path, code = execute(
        tmp_path, Books(markets, books), {"CME_FEDWATCH_ACCESS_TOKEN": "nope"},
        get=get, post=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("post")),
        now=NOW,
    )
    assert code == 0
    doc = json.loads(path.read_text())
    assert doc["fedwatch"]["available"] is False
    assert doc["fedwatch"]["reason"] == "unauthorized"
    assert "nope" not in path.read_text()


def test_wrapped_forecast_and_calendar_payloads():
    def get(url, _headers, _params):
        if url.endswith("/meetings/future"):
            return 200, {"data": [{"meetingDt": "2026-12-09", "daysRemaining": 3}]}
        return 200, {
            "forecasts": [{"meetingDt": "2026-12-09", "rateRange": DEC_RANGES, "productCode": "ZQZ6"}],
            "metadata": {"type": "page", "totalElements": 1},
        }

    doc = fetch_fedwatch({"CME_FEDWATCH_ACCESS_TOKEN": "t"}, get=get)
    assert doc["available"] is True
    assert doc["calendar"] == ["2026-12-09"]
    assert doc["meetings"][0]["product_code"] == "ZQZ6"
    assert doc["meetings"][0]["ranges"][2]["lower_bp"] == 400


def test_server_error_is_retried_once():
    seen = {"n": 0}

    def get(url, _headers, _params):
        seen["n"] += 1
        if url.endswith("/meetings/future"):
            return 200, {"meetings": [{"meetingDt": "2026-12-09"}]}
        if seen["n"] < 3:
            return 500, {"message": "later"}
        return 200, {"meetingDt": "2026-12-09", "rateRange": DEC_RANGES}

    doc = fetch_fedwatch({"CME_FEDWATCH_ACCESS_TOKEN": "t"}, get=get)
    assert doc["available"] is True
    assert doc["meetings"][0]["ranges"][1]["probability"] == 0.7


def test_all_book_failures_write_the_file_and_exit_nonzero(tmp_path):
    markets, books = _sample()
    path, code = execute(tmp_path, Books(markets, books, fail_books=True), {}, now=NOW)
    assert code == 1
    doc = json.loads(path.read_text())
    assert doc["summary"]["books_ok"] == 0
    assert all(m["book_error"] for m in doc["markets"])


def test_no_markets_is_an_error(tmp_path):
    path, code = execute(tmp_path, Books([], {}), {}, now=NOW)
    assert code == 1 and path is None


def test_cli_help_and_public_client(tmp_path, monkeypatch):
    proc = subprocess.run(
        [sys.executable, "-m", "h18.log", "--help"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0
    assert "FedWatch" in proc.stdout

    seen = {}

    class Empty:
        def __init__(self, **kw):
            seen.update(kw)

        def markets(self, **_p):
            return []

    monkeypatch.setattr("h18.log.Kalshi", Empty)
    assert main(["--out", str(tmp_path)]) == 1
    assert seen.get("authenticate") is False


def test_package_does_not_reference_order_routes():
    text = "\n".join(p.read_text() for p in (ROOT / "h18").glob("*.py"))
    for banned in ("/portfolio/orders", "create_order", "place_order", "cancel_order"):
        assert banned not in text
