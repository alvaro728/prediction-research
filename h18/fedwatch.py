"""CME FedWatch End-of-Day API, or an explicit gap when it cannot be called.

There is no unauthenticated FedWatch feed. Production GET
https://markets.api.cmegroup.com/fedwatch/v1/forecasts returned 401 on
6 Dec 2026. The paid End-of-Day API uses OAuth client credentials. This module
POSTs only to CME's token endpoint. It does not place orders.
"""
from __future__ import annotations

import base64
import os
import re
from decimal import Decimal
from typing import Callable

import requests

from h18.outcomes import meeting_date, to_bp, to_prob

_FRED_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")

BASE_URL = "https://markets.api.cmegroup.com/fedwatch/v1"
TOKEN_URL = "https://auth.cmegroup.com/as/token.oauth2"
DOCS_URL = "https://www.cmegroup.com/market-data/market-data-api/fedwatch-api.html"
API_DOCS_URL = (
    "https://cmegroupclientsite.atlassian.net/wiki/spaces/EPICSANDBOX/pages/"
    "457320466/CME+FedWatch+End-of-Day+API"
)
OAUTH_DOCS_URL = (
    "https://cmegroupclientsite.atlassian.net/wiki/display/EPICSANDBOX/"
    "Client+API+Service+Adoption+using+OAuth+2.0+Protocol"
)
UA = "prediction-research/0.1 (read-only research)"

# Checked live on 6 Dec 2026: unauthenticated GET returned this status.
UNAUTHENTICATED_STATUS = 401

NO_CREDENTIALS_DETAIL = (
    "CME does not publish FedWatch probabilities on a public unauthenticated "
    "endpoint. GET "
    + BASE_URL
    + "/forecasts returned 401 on 6 Dec 2026. The End-of-Day API is a paid "
    "OAuth product (about $25/month): "
    + DOCS_URL
    + ". Set CME_FEDWATCH_CLIENT_ID and CME_FEDWATCH_CLIENT_SECRET, or a "
    "short-lived CME_FEDWATCH_ACCESS_TOKEN. The Atlanta Fed Market Probability "
    "Tracker is not a substitute: it is an options-implied distribution for "
    "three-month compounded SOFR, not the meeting-by-meeting 30-day fed funds "
    "probabilities FedWatch reports."
)

Get = Callable[..., tuple]
Post = Callable[..., tuple]


def fetch_fedwatch(env: dict | None = None, get: Get | None = None, post: Post | None = None) -> dict:
    """FedWatch section of a snapshot. Never raises for auth or HTTP failure."""
    env = os.environ if env is None else env
    get = get or _requests_get
    post = post or _requests_post
    base = (env.get("CME_FEDWATCH_BASE") or BASE_URL).rstrip("/")
    token, auth_gap = _token(env, post)
    if auth_gap:
        return _gap(auth_gap[0], auth_gap[1], base)
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": UA}
    m_status, m_body = _get(get, base + "/meetings/future", headers)
    if m_status == 401 or m_status == 403:
        return _gap("unauthorized", f"GET /meetings/future -> {m_status}", base, calendar_status=m_status)
    dates = _dates(m_body) if m_status == 200 else []
    f_status, f_body, f_calls = _forecasts(get, base, headers, dates)
    if f_status in (401, 403):
        return _gap("unauthorized", f"GET /forecasts -> {f_status}", base, calendar_status=m_status)
    if f_status != 200:
        return _gap(
            "http_error",
            f"GET /forecasts -> {f_status}",
            base,
            calendar_status=m_status,
            calendar=dates,
        )
    meetings = _normalize(f_body)
    if dates and len([m for m in meetings if m["ranges"]]) < len(dates):
        coverage, coverage_detail = "partial", (
            f"{len(meetings)} forecast payloads for {len(dates)} calendar dates"
        )
    elif dates:
        coverage, coverage_detail = "complete", None
    else:
        coverage, coverage_detail = "unfiltered", (
            "No meeting list, so /forecasts was called with no date filter. "
            "CME documents that as the upcoming meeting only."
        )
    if not any(m["ranges"] for m in meetings):
        return _gap(
            "parse_failed",
            "Forecast response had no rate-range probabilities.",
            base,
            calendar=dates,
            raw_forecasts=f_body,
            raw_meetings=m_body if m_status == 200 else None,
        )
    return {
        "available": True,
        "source": "cme-fedwatch-eod",
        "base_url": base,
        "docs_url": DOCS_URL,
        "api_docs_url": API_DOCS_URL,
        "calendar": dates,
        "meetings": meetings,
        "coverage": coverage,
        "coverage_detail": coverage_detail,
        "raw_forecasts": f_body,
        "raw_meetings": m_body if m_status == 200 else None,
        "forecast_requests": f_calls,
    }


def _token(env: dict, post: Post) -> tuple[str | None, tuple[str, str] | None]:
    token = (env.get("CME_FEDWATCH_ACCESS_TOKEN") or "").strip()
    if token:
        return token, None
    client_id = (env.get("CME_FEDWATCH_CLIENT_ID") or "").strip()
    secret = (env.get("CME_FEDWATCH_CLIENT_SECRET") or "").strip()
    if not client_id or not secret:
        return None, ("no_credentials", NO_CREDENTIALS_DETAIL)
    url = (env.get("CME_FEDWATCH_TOKEN_URL") or TOKEN_URL).strip()
    basic = base64.b64encode(f"{client_id}:{secret}".encode()).decode("ascii")
    headers = {
        "Authorization": f"Basic {basic}",
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
        "User-Agent": UA,
    }
    try:
        status, body = post(url, headers, {"grant_type": "client_credentials"})
    except requests.RequestException as e:
        return None, ("auth_failed", f"token endpoint {type(e).__name__}")
    if status != 200 or not isinstance(body, dict) or not body.get("access_token"):
        return None, ("auth_failed", f"token endpoint -> {status}")
    return str(body["access_token"]), None


def _get(get: Get, url: str, headers: dict, params: dict | None = None) -> tuple[int, object]:
    status, body = 0, None
    for attempt in range(2):
        try:
            status, body = get(url, headers, params)
        except requests.RequestException as e:
            return 0, type(e).__name__
        if status == 429 or (isinstance(status, int) and status >= 500):
            if attempt == 0:
                continue
        break
    return status, body


def _forecasts(get, base, headers, dates: list[str]) -> tuple[int, object, int]:
    params = {"meetingDt": ",".join(dates)} if dates else None
    status, body = _get(get, base + "/forecasts", headers, params)
    if status != 400 or len(dates) <= 1:
        return status, body, 1
    bodies = []
    calls = 1
    ok = False
    for d in dates:
        st, bd = _get(get, base + "/forecasts", headers, {"meetingDt": d})
        calls += 1
        bodies.append(bd)
        if st == 200:
            ok = True
        elif st in (401, 403):
            return st, bd, calls
    if not ok:
        return status, bodies, calls
    return 200, bodies, calls


def _dates(payload) -> list[str]:
    found = []
    for row in _dicts(payload):
        for key in ("meetingDt", "meetingDate", "date"):
            d = meeting_date(row.get(key))
            if d:
                found.append(d)
                break
    return list(dict.fromkeys(found))


def _normalize(payload) -> list[dict]:
    bodies = payload if isinstance(payload, list) and payload and all(isinstance(x, (dict, list)) for x in payload) else [payload]
    # A fan-out stores a list of response bodies. A single body may itself be a list of meetings.
    if isinstance(payload, list) and payload and isinstance(payload[0], dict) and (
        "meetingDt" in payload[0] or "rateRange" in payload[0]
    ):
        bodies = [payload]
    meetings = []
    seen = set()
    for body in bodies:
        for row in _dicts(body):
            item = _one(row)
            if not item or item["meeting_dt"] in seen:
                continue
            seen.add(item["meeting_dt"])
            meetings.append(item)
    meetings.sort(key=lambda m: m["meeting_dt"])
    return meetings


def _one(row: dict) -> dict | None:
    dt = None
    for key in ("meetingDt", "meetingDate", "date"):
        dt = meeting_date(row.get(key))
        if dt:
            break
    if not dt:
        return None
    raw_ranges = row.get("rateRange") or row.get("rateRanges") or row.get("ranges") or []
    if isinstance(raw_ranges, dict):
        raw_ranges = [raw_ranges]
    ranges = []
    for r in raw_ranges if isinstance(raw_ranges, list) else []:
        if not isinstance(r, dict):
            continue
        lo = to_bp(r.get("lowerRt", r.get("lower_bp", r.get("lower"))))
        hi = to_bp(r.get("upperRt", r.get("upper_bp", r.get("upper"))))
        prob = to_prob(r.get("probability"))
        if lo is None or hi is None or prob is None or hi <= lo:
            continue
        ranges.append({"lower_bp": lo, "upper_bp": hi, "probability": prob})
    product = row.get("productCode")
    return {
        "meeting_dt": dt,
        "reporting_dt": row.get("reportingDt") or row.get("reportingDate"),
        "calculation_ts": row.get("calculationTimestamp"),
        "product_code": product if isinstance(product, (str, list)) else None,
        "ranges": ranges,
    }


def _dicts(payload) -> list[dict]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("forecasts", "data", "meetings", "results", "items", "content"):
        val = payload.get(key)
        if isinstance(val, list):
            return [x for x in val if isinstance(x, dict)]
    if any(k in payload for k in ("meetingDt", "meetingDate", "rateRange", "rateRanges")):
        return [payload]
    for val in payload.values():
        if isinstance(val, list) and val and isinstance(val[0], dict):
            if any(k in val[0] for k in ("meetingDt", "meetingDate", "rateRange")):
                return [x for x in val if isinstance(x, dict)]
    return []


def _gap(reason: str, detail: str, base: str, **extra) -> dict:
    body = {
        "available": False,
        "source": "cme-fedwatch-eod",
        "base_url": base,
        "docs_url": DOCS_URL,
        "api_docs_url": API_DOCS_URL,
        "oauth_docs_url": OAUTH_DOCS_URL,
        "reason": reason,
        "detail": detail,
        "meetings": [],
    }
    body.update(extra)
    return body


def _requests_get(url, headers=None, params=None):
    r = requests.get(url, headers=headers, params=params, timeout=20)
    return r.status_code, _body(r)


def _requests_post(url, headers, data):
    r = requests.post(url, headers=headers, data=data, timeout=20)
    return r.status_code, _body(r)


def _body(r: requests.Response):
    try:
        return r.json()
    except ValueError:
        return (r.text or "")[:2000]


FRED_UPPER = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFEDTARU"
FRED_LOWER = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFEDTARL"


def fetch_target(get: Get | None = None) -> dict:
    """Current federal funds target range from public FRED, in basis points.

    Used only after a FedWatch payload exists, to crosswalk the next meeting.
    No API key. DFEDTARU is the upper bound and DFEDTARL the lower, in percent.
    """
    get = get or _fred_get
    try:
        su, upper_text = get(FRED_UPPER)
        sl, lower_text = get(FRED_LOWER)
    except requests.RequestException as e:
        return {"available": False, "reason": "network_error", "detail": type(e).__name__}
    if su != 200 or sl != 200:
        return {"available": False, "reason": "http_error", "detail": f"DFEDTARU {su}, DFEDTARL {sl}"}
    up, up_day = _latest_bp(upper_text)
    lo, lo_day = _latest_bp(lower_text)
    if up is None or lo is None or up <= lo:
        return {"available": False, "reason": "parse_failed", "detail": "FRED target range missing or inverted"}
    return {
        "available": True,
        "source": "fred",
        "upper_series": "DFEDTARU",
        "lower_series": "DFEDTARL",
        "upper_bp": up,
        "lower_bp": lo,
        "upper_as_of": up_day,
        "lower_as_of": lo_day,
        "docs_url": "https://fred.stlouisfed.org/series/DFEDTARU",
    }


def _fred_get(url):
    r = requests.get(url, headers={"User-Agent": UA}, timeout=20)
    return r.status_code, r.text


def _latest_bp(csv_text: str) -> tuple[int | None, str | None]:
    last = None
    for line in (csv_text or "").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2 or not _FRED_DAY.match(parts[0]):
            continue
        if parts[1] in {"", "."}:
            continue
        try:
            percent = Decimal(parts[1])
        except Exception:
            continue
        last = (int((percent * 100).to_integral_value()), parts[0])
    return last if last else (None, None)
