"""Kalshi market-data subscription validation and exact bid book state."""

from collections import OrderedDict
from decimal import Decimal, InvalidOperation, localcontext
import json

from marketdata.export_e1 import exact

CHANNELS = {1: "orderbook_delta", 2: "trade"}
BOOK_MESSAGES = {"orderbook_snapshot", "orderbook_delta"}


class StreamGap(ValueError):
    """The connection no longer provides a trustworthy history."""


def number(value):
    try:
        result = exact(value)
    except (InvalidOperation, TypeError, ValueError) as error:
        raise StreamGap("invalid fixed-point value") from error
    if result is None:
        raise StreamGap("missing fixed-point value")
    return result


class BidBook:
    """YES and NO bid ladders. Each snapshot replaces the previous state."""

    def __init__(self, yes, no):
        self.levels = {}
        for side, levels in (("yes", yes), ("no", no)):
            state = {}
            if levels is not None and not isinstance(levels, list):
                raise StreamGap("invalid snapshot ladder")
            for level in levels or []:
                if not isinstance(level, list) or len(level) != 2:
                    raise StreamGap("invalid snapshot level")
                price, size = map(number, level)
                if not 0 <= price <= 1 or size < 0 or price in state:
                    raise StreamGap("invalid or repeated snapshot level")
                if size:
                    state[price] = size
            self.levels[side] = state

    def apply(self, side, price, change):
        if side not in self.levels or not 0 <= price <= 1:
            raise StreamGap("invalid delta side or price")
        levels = self.levels[side]
        with localcontext() as ctx:
            ctx.prec = 40
            size = number(levels.get(price, Decimal(0)) + change)
        if size < 0:
            raise StreamGap("delta produces negative depth")
        if size:
            levels[price] = size
        else:
            levels.pop(price, None)
        return size

    def top(self):
        yes, no = (max(self.levels[side], default=None) for side in ("yes", "no"))
        return {
            "best_yes_bid": yes, "yes_bid_size": self.levels["yes"].get(yes),
            "best_yes_ask": 1 - no if no is not None else None, "yes_ask_size": self.levels["no"].get(no),
        }


class MarketStream:
    """A single connection epoch. Resynchronization always starts a fresh epoch."""

    def __init__(self, tickers):
        self.tickers = frozenset(tickers)
        self.channels = {}
        self.last = {}
        self.fingerprints = OrderedDict()
        self.books = {}

    def receive(self, frame):
        kind = frame.get("type")
        msg = frame.get("msg")
        if kind == "error":
            raise StreamGap(f"venue subscription error, code {msg.get('code') if isinstance(msg, dict) else 'unknown'}")
        if kind == "subscribed":
            if not isinstance(msg, dict) or CHANNELS.get(frame.get("id")) != msg.get("channel"):
                raise StreamGap("unrecognized subscription acknowledgment")
            sid = msg.get("sid")
            if type(sid) is not int or sid in self.channels or msg["channel"] in self.channels.values():
                raise StreamGap("invalid subscription id")
            self.channels[sid] = msg["channel"]
            return {"kind": "subscription_ack", "sid": sid}
        if kind not in BOOK_MESSAGES | {"trade", "ok"}:
            raise StreamGap("unexpected WebSocket message type")

        sid, seq = frame.get("sid"), frame.get("seq")
        if type(sid) is not int or type(seq) is not int or seq < 0 or sid not in self.channels:
            raise StreamGap("unknown subscription or missing sequence")
        channel = self.channels[sid]
        if kind in BOOK_MESSAGES and channel != "orderbook_delta" or kind == "trade" and channel != "trade":
            raise StreamGap("message does not match its subscription")
        last = self.last.get(sid)
        signature = json.dumps({"type": kind, "msg": msg}, sort_keys=True, default=str)
        key = (sid, seq)
        if last is not None and seq <= last:
            if self.fingerprints.get(key) == signature:
                return {"kind": "ws_duplicate", "sid": sid, "seq": seq}
            raise StreamGap(f"conflicting or unverified sequence {seq} on subscription {sid}")
        if last is not None and seq != last + 1:
            raise StreamGap(f"sequence gap on subscription {sid}: expected {last + 1}, got {seq}")
        self.last[sid] = seq
        self.fingerprints[key] = signature
        if len(self.fingerprints) > 256:
            self.fingerprints.popitem(last=False)

        if kind == "ok":
            return {"kind": "ws_ack", "sid": sid, "seq": seq}
        if not isinstance(msg, dict) or msg.get("market_ticker") not in self.tickers:
            raise StreamGap("message is missing its selected market")
        ticker = msg["market_ticker"]
        event = {"ticker": ticker, "sid": sid, "seq": seq}
        if kind == "trade":
            return {**event, "kind": "trade"}
        if kind == "orderbook_snapshot":
            yes, no = msg.get("yes_dollars_fp"), msg.get("no_dollars_fp")
            book = self.books[ticker] = BidBook(yes, no)
            return {**event, "kind": "book", "yes": yes or [], "no": no or [], **book.top()}
        if ticker not in self.books:
            raise StreamGap("book delta arrived before a snapshot")
        book = self.books[ticker]
        price, change = number(msg.get("price_dollars")), number(msg.get("delta_fp"))
        side = msg.get("side")
        size = book.apply(side, price, change)
        return {**event, "kind": "book_delta", "side": side, "price": price, "change": change,
                "size_after": size, **book.top()}
