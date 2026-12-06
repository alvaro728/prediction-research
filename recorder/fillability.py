"""Whether the leading side of an H1 book can be bought.

Kalshi publishes bids only. A YES ask is a NO bid, and a NO ask is a YES bid.
`no_ask` means that ladder is empty: there is no price at which the leading
side can be bought, at any size. A thin ladder is a different fact; the kill
rule still requires 100 contracts of depth before it counts an edge.
"""
from __future__ import annotations

from prlib.book import Book, walk


def leading_fill(book: Book, side: str, size: float) -> dict:
    asks = book.asks(side)
    filled, vwap = walk(asks, size)
    return {
        "no_ask": not asks,
        "best_ask": asks[0][0] if asks else float("nan"),
        "ask_size": asks[0][1] if asks else 0.0,
        "filled": filled,
        "vwap": vwap,
    }
