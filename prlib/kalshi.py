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

import os
import time
from typing import Any, Iterator

import requests

from . import auth as _auth

DEFAULT_BASE = "https://api.elections.kalshi.com/trade-api/v2"
API_PREFIX = "/trade-api/v2"


class KalshiError(RuntimeError):
    pass


class Kalshi:
    def __init__(
        self,
        base: str | None = None,
        min_interval: float | None = None,
        signer: "_auth.Signer | None" = None,
        timeout: float = 15.0,
    ) -> None:
        self.base = (base or os.environ.get("KALSHI_BASE") or DEFAULT_BASE).rstrip("/")
        self.signer = signer if signer is not None else _auth.Signer.from_env()
        # Unauthenticated limits are separate and undocumented; stay polite.
        if min_interval is None:
            min_interval = 0.06 if self.signer else 0.12
        self.min_interval = min_interval
        self.timeout = timeout
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "prediction-research/0.1 (read-only research)"
        self._last = 0.0

    # ------------------------------------------------------------------ core
    def get(self, path: str, **params: Any) -> dict:
        params = {k: v for k, v in params.items() if v is not None}
        url = self.base + path
        for attempt in range(6):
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
                if attempt == 5:
                    raise KalshiError(f"GET {path} failed: {e}") from e
                time.sleep(1.5 * 2**attempt)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(min(30, 1.0 * 2**attempt))
                continue
            if r.status_code >= 400:
                raise KalshiError(f"GET {path} -> {r.status_code}: {r.text[:300]}")
            return r.json()
        raise KalshiError(f"GET {path} kept failing (rate limit or server error)")

    def paginate(self, path: str, key: str, max_pages: int | None = None, **params: Any) -> Iterator[dict]:
        cursor = None
        pages = 0
        while True:
            data = self.get(path, cursor=cursor, **params)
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
