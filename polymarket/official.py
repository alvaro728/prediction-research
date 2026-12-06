"""Read-only client for Polymarket's public APIs.

Gamma (market metadata), Data API v2 (trades, wallets, prices), and the CLOB
(live book, fees, quotes). No authentication, no order methods, no keys.
Docs checked 6 December 2026: https://docs.polymarket.com/api-reference/data-api/overview
and https://institute.polymarket.com/data.
"""
from __future__ import annotations

import json
import time
from decimal import Decimal
from typing import Any, Iterator

import requests

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
DATA = "https://data-api.polymarket.com"
MARKET_WS = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
USER_AGENT = "prediction-research/0.1 (read-only research)"


class PolymarketReadError(RuntimeError):
    pass


def parse_body(text: str) -> Any:
    if not text:
        return None
    return json.loads(text, parse_float=Decimal)


class PublicClient:
    """GET-only. A 429 or 503 is retried once after Retry-After, capped at 15s."""

    def __init__(self, min_interval: float = 0.4, timeout: float = 20.0, session: Any | None = None) -> None:
        self.min_interval = min_interval
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", USER_AGENT)
        self.session.headers.setdefault("Accept", "application/json")
        self.session.headers.setdefault("Cache-Control", "no-cache")
        self._last = 0.0

    def get(self, base: str, path: str, **params: Any) -> dict:
        params = {k: v for k, v in params.items() if v is not None}
        url = base.rstrip("/") + path
        delay = self.min_interval - (time.monotonic() - self._last)
        if delay > 0:
            time.sleep(delay)
        response = self._get_once(url, params)
        self._last = time.monotonic()
        if response.status_code in (429, 503):
            wait = _retry_after(response.headers)
            time.sleep(wait)
            response = self._get_once(url, params)
            self._last = time.monotonic()
        received = time.time_ns()
        if response.status_code >= 400:
            raise PolymarketReadError(
                f"GET {path} -> {response.status_code}: {response.text[:300]}"
            )
        return {
            "provider": _provider(base),
            "endpoint": path,
            "params": params,
            "url": response.url,
            "status": response.status_code,
            "received_at_ns": received,
            "headers": _keep_headers(response.headers),
            "body": parse_body(response.text),
        }

    def _get_once(self, url: str, params: dict) -> Any:
        try:
            return self.session.get(url, params=params, timeout=self.timeout)
        except requests.RequestException as exc:
            raise PolymarketReadError(f"GET {url} failed: {exc}") from exc

    def data_pages(self, path: str, *, limit: int, max_pages: int = 2, **params: Any) -> Iterator[dict]:
        """Cursor walk. Filters must stay identical across pages (Data API v2 feeds)."""
        cursor = None
        for _ in range(max_pages):
            query = dict(params)
            if cursor:
                query["cursor"] = cursor
            else:
                query["limit"] = limit
            page = self.get(DATA, path, **query)
            yield page
            pagination = (page["body"] or {}).get("pagination") or {}
            cursor = pagination.get("next_cursor")
            if not cursor:
                return

    def sample_market_ws(self, asset_id: str, *, seconds: float = 8.0, max_messages: int = 8) -> list[dict]:
        """Public market channel. Sends PING and closes. Does not subscribe to the user channel."""
        from websockets.sync.client import connect

        frames: list[dict] = []
        with connect(
            MARKET_WS, open_timeout=15, close_timeout=2, max_size=8_000_000,
            additional_headers={"User-Agent": USER_AGENT},
        ) as ws:
            ws.send(json.dumps({
                "assets_ids": [asset_id],
                "type": "market",
                "custom_feature_enabled": True,
            }))
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline and len(frames) < max_messages:
                try:
                    message = ws.recv(timeout=max(0.1, deadline - time.monotonic()))
                except TimeoutError:
                    ws.send("PING")
                    continue
                received = time.time_ns()
                if isinstance(message, bytes):
                    message = message.decode()
                if message == "PONG":
                    frames.append({"kind": "pong", "received_at_ns": received})
                    continue
                frames.append({
                    "kind": "message",
                    "received_at_ns": received,
                    "body": parse_body(message),
                })
        return frames


def _provider(base: str) -> str:
    if "gamma-api" in base:
        return "gamma"
    if "clob" in base:
        return "clob"
    return "data_v2"


def _keep_headers(headers: Any) -> dict:
    wanted = ("date", "retry-after", "x-trace-id", "x-ratelimit-limit", "x-ratelimit-remaining", "cf-ray")
    return {key: headers.get(key) for key in wanted if headers.get(key)}


def _retry_after(headers: Any) -> float:
    raw = headers.get("Retry-After") or headers.get("retry-after") or "1"
    try:
        return min(15.0, max(0.0, float(raw)))
    except (TypeError, ValueError):
        return 1.0
