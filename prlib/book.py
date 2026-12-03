"""Order book helpers.

Kalshi books list *bids only*, for YES and for NO, each sorted ascending by
price. A NO bid at p is a YES ask at 1 - p, so:

  best YES ask = 1 - best NO bid      (size = that NO bid's size)
  best NO  ask = 1 - best YES bid

Prices are dollars. Near 0 and 1 many series use deci-cent ticks
(`price_level_structure: tapered_deci_cent`: 0.1c steps under 10c and over 90c).
"""
from __future__ import annotations

from dataclasses import dataclass

Level = tuple[float, float]  # (price, size)


def parse_levels(levels) -> list[Level]:
    out = []
    for lv in levels or []:
        p, s = float(lv[0]), float(lv[1])
        if s > 0:
            out.append((p, s))
    out.sort()
    return out


@dataclass
class Book:
    yes_bids: list[Level]
    no_bids: list[Level]

    @classmethod
    def from_api(cls, ob: dict) -> "Book":
        # REST: orderbook_fp.{yes_dollars,no_dollars}; WS snapshot: {yes_dollars_fp,no_dollars_fp}
        y = ob.get("yes_dollars", ob.get("yes_dollars_fp", ob.get("yes")))
        n = ob.get("no_dollars", ob.get("no_dollars_fp", ob.get("no")))
        return cls(parse_levels(y), parse_levels(n))

    def asks(self, side: str) -> list[Level]:
        """Ask ladder for buying `side` ('yes' or 'no'), best (cheapest) first."""
        opp = self.no_bids if side == "yes" else self.yes_bids
        return sorted(((round(1 - p, 6), s) for p, s in opp), key=lambda x: x[0])

    def best_bid(self, side: str) -> Level | None:
        b = self.yes_bids if side == "yes" else self.no_bids
        return b[-1] if b else None

    def best_ask(self, side: str) -> Level | None:
        a = self.asks(side)
        return a[0] if a else None


def walk(asks: list[Level], qty: float) -> tuple[float, float]:
    """Buy up to `qty` through an ask ladder. Returns (filled, vwap)."""
    filled = cost = 0.0
    for p, s in asks:
        take = min(s, qty - filled)
        if take <= 0:
            break
        filled += take
        cost += take * p
    return filled, (cost / filled if filled else float("nan"))


class LiveBook:
    """Maintains a book from WebSocket orderbook_snapshot / orderbook_delta messages."""

    def __init__(self) -> None:
        self.levels = {"yes": {}, "no": {}}

    def snapshot(self, msg: dict) -> None:
        self.levels = {"yes": {}, "no": {}}
        for side, key in (("yes", "yes_dollars_fp"), ("no", "no_dollars_fp")):
            for p, s in parse_levels(msg.get(key) or msg.get(side + "_dollars")):
                self.levels[side][p] = s

    def delta(self, msg: dict) -> None:
        side = msg["side"]
        p = float(msg["price_dollars"])
        new = self.levels[side].get(p, 0.0) + float(msg["delta_fp"])
        if new <= 1e-9:
            self.levels[side].pop(p, None)
        else:
            self.levels[side][p] = new

    def book(self) -> Book:
        return Book(sorted(self.levels["yes"].items()), sorted(self.levels["no"].items()))
