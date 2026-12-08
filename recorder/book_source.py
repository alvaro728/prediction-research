"""Order-book source for the 1-second H1 loop.

`rest` is Kalshi's public order book and is the default. `auto` uses the
authenticated order-book WebSocket when a read-only key is available, and
otherwise stays on the public book. A missing or unreadable key does not
stop the recorder. Seconds with no WebSocket snapshot fall back to REST
inside the capture loop.

This sampler keeps the latest book for the H1 slots. Sequence-checked
archival capture remains `marketdata.kalshi_collect --transport ws`.
"""
from __future__ import annotations

import asyncio
import json
import os
import threading

from prlib.auth import Signer
from prlib.book import LiveBook

WS_URL = "wss://external-api-ws.kalshi.com/trade-api/ws/v2"
WS_PATH = "/trade-api/ws/v2"


def signer_for_books() -> tuple[Signer | None, str]:
    """Load a read-only signer, or explain why the public book will be used.

    Market-data-scoped variables win, so a recorder key is not used when Hugo
    has set the collector's pair. PEM text is accepted only for the recorder
    key, which is how a host injects the key without a file in the image.
    """
    if os.environ.get("KALSHI_MARKET_DATA_KEY_ID") and os.environ.get("KALSHI_MARKET_DATA_PRIVATE_KEY_PATH"):
        choice = ("KALSHI_MARKET_DATA_KEY_ID", "KALSHI_MARKET_DATA_PRIVATE_KEY_PATH", None)
    elif os.environ.get("KALSHI_KEY_ID") and os.environ.get("KALSHI_PRIVATE_KEY_PATH"):
        choice = ("KALSHI_KEY_ID", "KALSHI_PRIVATE_KEY_PATH", None)
    elif os.environ.get("KALSHI_KEY_ID") and (os.environ.get("KALSHI_PRIVATE_KEY") or "").strip():
        choice = ("KALSHI_KEY_ID", "KALSHI_PRIVATE_KEY_PATH", "KALSHI_PRIVATE_KEY")
    else:
        return None, "absent"
    try:
        signer = Signer.from_env(*choice)
    except (OSError, ValueError, TypeError) as error:
        return None, type(error).__name__
    if signer is None:
        return None, "absent"
    return signer, "ok"


def select_books(preference: str) -> tuple[str, str]:
    """Return `(rest|ws, note)`. Never raises for a missing key."""
    preference = (preference or "rest").lower()
    if preference not in {"rest", "ws", "auto"}:
        raise ValueError(f"unknown book source {preference}")
    if preference == "rest":
        return "rest", "public REST order book"
    signer, why = signer_for_books()
    if signer is None:
        if why == "absent":
            note = "no read-only Kalshi key in the environment; using the public REST order book"
        else:
            note = f"could not read the Kalshi key ({why}); using the public REST order book"
        return "rest", note
    return "ws", "websocket order book; public REST fills any second that has no snapshot yet"


class WsBookFeed:
    """Background orderbook_delta subscription. `levels` is None until a snapshot."""

    def __init__(self, signer: Signer, url: str | None = None) -> None:
        self.signer = signer
        self.url = url or os.environ.get("KALSHI_WS", WS_URL)
        self.disabled = False
        self.last_error: str | None = None
        self._books: dict[str, LiveBook] = {}
        self._seen: set[str] = set()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._tickers: list[str] = []

    @classmethod
    def from_env(cls) -> "WsBookFeed | None":
        signer, _why = signer_for_books()
        if signer is None:
            return None
        return cls(signer)

    def ingest(self, msg: dict) -> None:
        kind = msg.get("type")
        body = msg.get("msg") or {}
        if kind == "subscribed":
            self._ready.set()
            return
        if kind not in {"orderbook_snapshot", "orderbook_delta"}:
            return
        ticker = body.get("market_ticker")
        if not isinstance(ticker, str):
            return
        with self._lock:
            if kind == "orderbook_delta" and ticker not in self._seen:
                return
            book = self._books.setdefault(ticker, LiveBook())
            if kind == "orderbook_snapshot":
                book.snapshot(body)
                self._seen.add(ticker)
            else:
                book.delta(body)
        self._ready.set()

    def levels(self, ticker: str):
        if self.disabled:
            return None
        with self._lock:
            if ticker not in self._seen:
                return None
            book = self._books[ticker].book()
        return ([[p, s] for p, s in book.yes_bids], [[p, s] for p, s in book.no_bids])

    def start(self, tickers: list[str]) -> None:
        if self.disabled:
            return
        self.stop()
        self._stop = threading.Event()
        self._ready.clear()
        self._tickers = list(tickers)
        self._thread = threading.Thread(target=self._run, name="h1-ws-books", daemon=True)
        self._thread.start()

    def wait_ready(self, timeout: float) -> bool:
        return self._ready.wait(timeout)

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=5)
        self._thread = None

    def _run(self) -> None:
        try:
            asyncio.run(self._loop())
        except Exception as error:  # the capture loop keeps using REST
            self.last_error = type(error).__name__
            self.disabled = True

    async def _loop(self) -> None:
        from websockets.asyncio.client import connect

        backoff = 1
        while not self._stop.is_set() and not self.disabled:
            try:
                headers = self.signer.headers("GET", WS_PATH)
                async with connect(self.url, additional_headers=headers, open_timeout=10,
                                   close_timeout=3, ping_interval=15, ping_timeout=10, max_queue=32) as ws:
                    backoff = 1
                    await ws.send(json.dumps({"id": 1, "cmd": "subscribe", "params": {
                        "channels": ["orderbook_delta"], "market_tickers": self._tickers}}))
                    while not self._stop.is_set():
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=1)
                        except TimeoutError:
                            continue
                        try:
                            self.ingest(json.loads(raw))
                        except (json.JSONDecodeError, TypeError, ValueError, KeyError) as error:
                            self.last_error = type(error).__name__
            except Exception as error:
                self.last_error = type(error).__name__
                status = getattr(error, "status_code", None)
                status = status or getattr(getattr(error, "response", None), "status_code", None)
                if status in {401, 403}:
                    self.disabled = True
                    return
                if self._stop.is_set():
                    return
                await asyncio.sleep(backoff)
                backoff = min(30, backoff * 2)
