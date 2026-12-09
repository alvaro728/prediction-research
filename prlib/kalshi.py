"""Small Kalshi Trade API v2 client.

Market data (markets, events, series, order books, trades, historical tier)
is readable without an account. If KALSHI_KEY_ID and KALSHI_PRIVATE_KEY_PATH
are set, requests are signed, which gives the higher authenticated rate limits
and unlocks the CF Benchmarks passthrough (if the account has the entitlement).

This client is read-only on purpose. It has no order-placement methods
(ground rule 5: no tool holds a key that can place orders). Use a key created
with read/market-data permissions only.
"""
from __future__ import annotations

import logging
import os
import sys
import time
from typing import Any, Iterator

import requests

from . import auth as _auth

DEFAULT_BASE = "https://api.elections.kalshi.com/trade-api/v2"
API_PREFIX = "/trade-api/v2"
LOG = logging.getLogger(__name__)


class KalshiError(RuntimeError):
    def __init__(self, message: str, reason: str = "request_error", raw=None) -> None:
        super().__init__(message)
        self.reason = reason
        self.raw = raw


def _shared_budget():
    """The host budget, or None when this process is not part of it.

    PR_RATE_BUDGET=1 is set by the collector units (and by the H1 wrapper).
    Local research commands leave it unset and keep the per-client interval.
    """
    if os.environ.get("PR_RATE_BUDGET", "").lower() not in {"1", "true", "yes", "on"}:
        return None
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)
    from recorder_h1.limiter import acquire, report_429, report_error, report_ok
    return acquire, report_429, report_ok, report_error


class Kalshi:
    # The H1 wrapper checks this. When it is set, Kalshi.get already takes a
    # shared slot, and the wrapper must not space the same request again.
    uses_shared_budget = True

    def __init__(
        self,
        base: str | None = None,
        min_interval: float | None = None,
        signer: "_auth.Signer | None" = None,
        timeout: float = 15.0,
        max_attempts: int = 6,
        authenticate: bool = True,
        parse_float=None,
    ) -> None:
        self.base = (base or os.environ.get("KALSHI_BASE") or DEFAULT_BASE).rstrip("/")
        self.signer = (signer if signer is not None else _auth.Signer.from_env()) if authenticate else None
        # Unauthenticated limits are separate and undocumented; stay polite.
        if min_interval is None:
            min_interval = 0.06 if self.signer else 0.12
        self.min_interval = min_interval
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.parse_float = parse_float
        self.response_received_at_ns: int | None = None
        self.response_received_at: float | None = None
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "prediction-research/0.1 (read-only research)"
        self._last = 0.0

    # ------------------------------------------------------------------ core
    def get(self, path: str, **params: Any) -> dict:
        params = {k: v for k, v in params.items() if v is not None}
        url = self.base + path
        self.response_received_at = None
        self.response_received_at_ns = None
        for attempt in range(self.max_attempts):
            budget = _shared_budget()
            if budget:
                budget[0](os.environ.get("PR_RATE_ROLE", "other"))
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            headers = {}
            if self.signer:
                headers = self.signer.headers("GET", API_PREFIX + path)
            self._last = time.monotonic()
            try:
                r = self.s.get(url, params=params, headers=headers, timeout=self.timeout)
            except requests.RequestException as e:  # network blip
                if attempt == self.max_attempts - 1:
                    if budget:
                        budget[3]()
                    reason = "timeout" if isinstance(e, requests.Timeout) else "network_error"
                    raise KalshiError(f"GET {path}: {type(e).__name__}", reason) from e
                LOG.warning("GET %s: %s, retrying", path, type(e).__name__)
                time.sleep(1.5 * 2**attempt)
                continue
            self.response_received_at_ns = time.time_ns()
            self.response_received_at = self.response_received_at_ns / 1_000_000_000
            if r.status_code == 429 or r.status_code >= 500:
                if budget and r.status_code == 429:
                    cooldown = budget[1]()
                    print(f"[limiter] 429 on {path}; global cooldown {cooldown:.0f}s", file=sys.stderr, flush=True)
                    if attempt < self.max_attempts - 1:
                        continue
                elif attempt < self.max_attempts - 1:
                    LOG.warning("GET %s: HTTP %s, backing off", path, r.status_code)
                    time.sleep(min(30, 1.0 * 2**attempt))
                    continue
            if r.status_code >= 400:
                if budget and r.status_code != 429:
                    budget[3]()
                raise KalshiError(f"GET {path} -> HTTP {r.status_code}", f"http_{r.status_code}", r.content)
            try:
                body = r.json(parse_float=self.parse_float) if self.parse_float else r.json()
            except ValueError as e:
                if budget:
                    budget[3]()
                raise KalshiError(f"GET {path}: invalid JSON", "invalid_payload", r.content) from e
            if budget:
                budget[2]()
            return body
        raise KalshiError(f"GET {path}: no request attempts")

    def paginate(self, path: str, key: str, max_pages: int | None = None, **params: Any) -> Iterator[dict]:
        cursor = None
        pages = 0
        while True:
            data = self.get(path, cursor=cursor, **params)
            if not isinstance(data, dict) or (data.get(key) is not None and not isinstance(data[key], list)):
                raise KalshiError(f"GET {path}: invalid {key} page", "invalid_payload")
            for item in data.get(key) or []:
                yield item
            cursor = data.get("cursor")
            pages += 1
            if not cursor or (max_pages and pages >= max_pages):
                return

    # --------------------------------------------------------------- helpers
    def market(self, ticker: str) -> dict:
        return self.get(f"/markets/{ticker}")["market"]

    def markets(self, **params: Any) -> Iterator[dict]:
        params.setdefault("limit", 1000)
        return self.paginate("/markets", "markets", **params)

    def events(self, **params: Any) -> Iterator[dict]:
        params.setdefault("limit", 200)
        return self.paginate("/events", "events", **params)

    def series(self, ticker: str) -> dict:
        return self.get(f"/series/{ticker}")["series"]

    def series_list(self, **params: Any) -> list[dict]:
        return self.get("/series", **params).get("series") or []

    def orderbook(self, ticker: str, depth: int | None = None) -> dict:
        return self.get(f"/markets/{ticker}/orderbook", depth=depth).get("orderbook_fp") or {}

    def trades(self, **params: Any) -> Iterator[dict]:
        params.setdefault("limit", 1000)
        return self.paginate("/markets/trades", "trades", **params)

    def historical_cutoff(self) -> dict:
        return self.get("/historical/cutoff")

    def historical_markets(self, **params: Any) -> Iterator[dict]:
        params.setdefault("limit", 1000)
        return self.paginate("/historical/markets", "markets", **params)

    def historical_trades(self, **params: Any) -> Iterator[dict]:
        params.setdefault("limit", 1000)
        return self.paginate("/historical/trades", "trades", **params)

    def cfb_history(self, index_id: str, timestamp_iso: str, timespan: str = "HOUR") -> dict:
        """CF Benchmarks history passthrough. Needs a signed request and entitlement."""
        if not self.signer:
            raise KalshiError("CF Benchmarks passthrough needs a Kalshi API key (see README).")
        return self.get("/cfbenchmarks/history/values", id=index_id, timespan=timespan, timestamp=timestamp_iso)


def f(x: Any, default: float = 0.0) -> float:
    """Parse Kalshi fixed-point strings ("0.6800", "1439.81") to float."""
    if x is None or x == "":
        return default
    try:
        return float(x)
    except (TypeError, ValueError):
        return default
