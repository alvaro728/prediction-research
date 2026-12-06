"""H2 quoted-spread and event-clustered interval math.

The December 2026 workbench run measured the longshot gap from hourly candle
VWAP and subtracted half the hourly bar's *closing* bid-ask. That close is one
quote, at the end of the hour, and it is often tighter than the quotes that
were up while the hour traded.

A candlestick records two simultaneous top-of-book quotes, the open and the
close, for the YES bid and the YES ask. ``quoted_spread`` uses those, not the
trade close. Historical books (size at the bid and ask) are not in the candle,
so this is the inside spread, not the spread at size.

Fees use ``prlib.fees`` at direct-member (centicent) precision, on the NO price,
which is what a seller of a cheap YES pays. Cent rounding in ``mechanics`` is
the larger, conservative figure.
"""
from __future__ import annotations

import math

import numpy as np

from prlib.fees import DIRECT, taker_fee

LONGSHOT = 0.10


def as_float(x) -> float | None:
    if x is None or x == "":
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    return v


def dollar_field(book: dict | None, which: str) -> float | None:
    """Read ``which`` from a candlestick OHLC object.

    Live candles use ``close_dollars``. Historical candles use ``close``.
    """
    if not isinstance(book, dict):
        return None
    return as_float(book.get(f"{which}_dollars", book.get(which)))


def leg_spread(bid: float | None, ask: float | None) -> float | None:
    """Full top-of-book spread at one instant.

    A missing side comes back as a bid of 0 or an ask of 1. A locked or crossed
    book is not a quote a seller can hit and a buyer can lift.
    """
    if bid is None or ask is None:
        return None
    if bid <= 0 or ask >= 1 or ask <= bid:
        return None
    return ask - bid


def quoted_spread(yes_bid: dict | None, yes_ask: dict | None, how: str = "open_close") -> float | None:
    """Full YES spread from one candlestick's bid and ask.

    ``close`` is the workbench measure (the bar's last quote only).
    ``open_close`` averages the two-sided open and close quotes.
    ``wider`` takes the wider of those two, so a tight close cannot hide a
    wider quote at the open.
    """
    if how == "close":
        return leg_spread(dollar_field(yes_bid, "close"), dollar_field(yes_ask, "close"))
    if how not in ("open_close", "wider"):
        raise ValueError(how)
    spreads = []
    for which in ("open", "close"):
        s = leg_spread(dollar_field(yes_bid, which), dollar_field(yes_ask, which))
        if s is not None:
            spreads.append(s)
    if not spreads:
        return None
    if how == "wider":
        return max(spreads)
    return sum(spreads) / len(spreads)


def quote_summary(yes_bid: dict | None, yes_ask: dict | None) -> dict | None:
    """Bids and spreads from the bar's simultaneous quotes. None if neither end is two-sided."""
    bids = []
    for which in ("open", "close"):
        b = dollar_field(yes_bid, which)
        a = dollar_field(yes_ask, which)
        if leg_spread(b, a) is not None:
            bids.append(b)
    avg = quoted_spread(yes_bid, yes_ask, "open_close")
    if avg is None or not bids:
        return None
    return {
        "bid_avg": sum(bids) / len(bids),
        "bid_min": min(bids),
        "spread_close": quoted_spread(yes_bid, yes_ask, "close"),
        "spread_avg": avg,
        "spread_wider": quoted_spread(yes_bid, yes_ask, "wider"),
    }


def no_side_taker_fee(yes_price: float, multiplier: float = 1.0, contracts: float = 100.0,
                      precision: float = DIRECT) -> float:
    """Taker fee per contract for buying NO against a YES priced at ``yes_price``.

    Selling the longshot means buying NO at ``1 - yes_price``. Direct-member
    rounding matches the fee a direct account pays; pass ``prlib.fees.CENT``
    for the conservative whole-cent case.
    """
    no_price = 1.0 - float(yes_price)
    if not (0.0 < no_price < 1.0):
        return 0.0
    m = 1.0 if multiplier is None else float(multiplier)
    return taker_fee(no_price, contracts, m, precision) / contracts


def row_net(price: float, settled_yes: float, fee: float, half: float) -> float:
    """Kill-rule net per contract: (price - YES outcome) - fee - half spread."""
    return float(price) - float(settled_yes) - float(fee) - float(half)


def weighted_mean(values, weights) -> float:
    v = np.asarray(values, dtype=float)
    w = np.asarray(weights, dtype=float)
    if v.shape != w.shape:
        raise ValueError("values and weights must have the same shape")
    if len(v) == 0:
        return float("nan")
    sw = float(w.sum())
    if not math.isfinite(sw) or sw <= 0:
        return float("nan")
    return float((v * w).sum() / sw)


def cluster_bootstrap_mean(values, weights, clusters, n_boot: int = 2000, seed: int = 7):
    """Volume-weighted mean and a percentile interval from resampling clusters.

    Rows that share an event settle together. Resampling those rows as if they
    were independent makes the interval too narrow. Returns
    ``(estimate, lo, hi, n_clusters)``. One cluster has no between-cluster
    variance, so the interval collapses to the estimate.
    """
    v = np.asarray(values, dtype=float)
    w = np.asarray(weights, dtype=float)
    c = np.asarray(clusters)
    if not (len(v) == len(w) == len(c)):
        raise ValueError("values, weights, and clusters must have the same length")
    if len(v) == 0 or n_boot < 1:
        return float("nan"), float("nan"), float("nan"), 0
    ok = np.isfinite(v) & np.isfinite(w) & (w > 0)
    v, w, c = v[ok], w[ok], c[ok]
    if len(v) == 0:
        return float("nan"), float("nan"), float("nan"), 0
    keys, inv = np.unique(c, return_inverse=True)
    n = len(keys)
    vw = np.zeros(n, dtype=float)
    ww = np.zeros(n, dtype=float)
    np.add.at(vw, inv, v * w)
    np.add.at(ww, inv, w)
    keep = ww > 0
    vw, ww = vw[keep], ww[keep]
    n = int(len(vw))
    if n == 0:
        return float("nan"), float("nan"), float("nan"), 0
    est = float(vw.sum() / ww.sum())
    if n == 1:
        return est, est, est, 1
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    samples = vw[idx].sum(axis=1) / ww[idx].sum(axis=1)
    lo, hi = (float(x) for x in np.percentile(samples, [2.5, 97.5]))
    return est, lo, hi, n


def summarize_rows(rows: list[dict], price_key: str, fee_key: str, half_key: str | None,
                   cluster_key: str = "event", market_key: str = "ticker",
                   n_boot: int = 2000, seed: int = 7) -> dict:
    """Volume-weighted gap, fee, half-spread and net, with event-clustered intervals.

    ``half_key`` None means the spread is already in the price (a sale at the
    bid), so the half-spread subtracted is zero and the fee is the only cost.
    """
    prices, ys, ws, fees, halves, clusters, markets = [], [], [], [], [], [], []
    for r in rows:
        price = r.get(price_key)
        fee = r.get(fee_key)
        half = 0.0 if half_key is None else r.get(half_key)
        y = r.get("y")
        w = r.get("vol")
        if None in (price, fee, half, y, w):
            continue
        if not all(math.isfinite(float(x)) for x in (price, fee, half, y, w)):
            continue
        if float(w) <= 0:
            continue
        prices.append(float(price))
        ys.append(float(y))
        ws.append(float(w))
        fees.append(float(fee))
        halves.append(float(half))
        clusters.append(r.get(cluster_key) or r.get(market_key))
        markets.append(r.get(market_key))
    empty = {
        "n_rows": 0, "n_markets": 0, "n_events": 0, "contracts": 0.0,
        "avg_price": None, "yes_rate": None, "gap": None, "gap_ci95": None,
        "avg_fee": None, "avg_half_spread": None, "net": None, "net_ci95": None,
        "supports_edge": False,
    }
    if not prices:
        return empty
    gap_i = [p - y for p, y in zip(prices, ys)]
    net_i = [g - f - h for g, f, h in zip(gap_i, fees, halves)]
    gap, glo, ghi, n_events = cluster_bootstrap_mean(gap_i, ws, clusters, n_boot=n_boot, seed=seed)
    net, nlo, nhi, n_events_2 = cluster_bootstrap_mean(net_i, ws, clusters, n_boot=n_boot, seed=seed)
    if n_events != n_events_2:
        raise RuntimeError("gap and net clustered on different event counts")
    return {
        "n_rows": len(prices),
        "n_markets": len({m for m in markets if m is not None}),
        "n_events": n_events,
        "contracts": float(sum(ws)),
        "avg_price": weighted_mean(prices, ws),
        "yes_rate": weighted_mean(ys, ws),
        "gap": gap,
        "gap_ci95": [glo, ghi],
        "avg_fee": weighted_mean(fees, ws),
        "avg_half_spread": weighted_mean(halves, ws),
        "net": net,
        "net_ci95": [nlo, nhi],
        # The kill rule fails unless the whole interval sits above zero.
        # One cluster is not an interval.
        "supports_edge": bool(n_events >= 2 and nlo > 0),
    }


def concentration(weights, labels, top: int = 5) -> dict:
    """Share of weight in the largest labels. Used to see if one event dominates."""
    w = np.asarray(weights, dtype=float)
    lab = np.asarray(labels)
    if len(w) == 0:
        return {"top_share": None, "top": []}
    keys, inv = np.unique(lab, return_inverse=True)
    sums = np.zeros(len(keys), dtype=float)
    np.add.at(sums, inv, w)
    total = float(sums.sum())
    if total <= 0:
        return {"top_share": None, "top": []}
    order = np.argsort(-sums)
    picked = []
    for i in order[:top]:
        picked.append({"label": str(keys[i]), "share": float(sums[i] / total)})
    return {"top_share": picked[0]["share"] if picked else None, "top": picked}


def candle_volume(candle: dict) -> float | None:
    for key in ("volume_fp", "volume"):
        v = as_float(candle.get(key))
        if v is not None:
            return v
    return None


def in_decision_window(end_ts: int, close_ts: int, min_hours: float = 24, max_hours: float = 72) -> bool:
    hours = (close_ts - end_ts) / 3600
    return min_hours <= hours <= max_hours


def request_periods(n_tickers: int, start_ts: int, end_ts: int, period_minutes: int) -> int:
    """Candlestick periods a batch request is charged, per Kalshi's window rule."""
    if n_tickers <= 0 or end_ts <= start_ts or period_minutes <= 0:
        return 0
    minutes = (end_ts - start_ts) / 60
    return int(math.ceil(minutes / period_minutes - 1e-9)) * n_tickers


def pack_candle_batches(items: list, start_of, end_of, period_minutes: int = 60,
                        max_periods: int = 9000, max_tickers: int = 100) -> list[tuple]:
    """Greedy packs of ``(start_ts, end_ts, items)`` that stay under the batch cap.

    Items should be sorted by start time. A single item that is already over
    the cap is returned alone so the caller can split or skip it.
    """
    batches = []
    cur: list = []
    cur_start = cur_end = None
    for it in items:
        s, e = int(start_of(it)), int(end_of(it))
        if e < s:
            s, e = e, s
        if not cur:
            cur, cur_start, cur_end = [it], s, e
            continue
        ns, ne = min(cur_start, s), max(cur_end, e)
        n = request_periods(len(cur) + 1, ns, ne, period_minutes)
        if n <= max_periods and len(cur) + 1 <= max_tickers:
            cur.append(it)
            cur_start, cur_end = ns, ne
        else:
            batches.append((cur_start, cur_end, cur))
            cur, cur_start, cur_end = [it], s, e
    if cur:
        batches.append((cur_start, cur_end, cur))
    return batches


def parse_candle(candle: dict, close_ts: int, min_hours: float = 24, max_hours: float = 72) -> dict | None:
    """One decision-window bar with its quoted spreads. None if it is outside the window or has no volume."""
    end = candle.get("end_period_ts")
    if end is None:
        return None
    end = int(end)
    if not in_decision_window(end, close_ts, min_hours, max_hours):
        return None
    vol = candle_volume(candle)
    if vol is None or vol <= 0:
        return None
    q = quote_summary(candle.get("yes_bid"), candle.get("yes_ask"))
    return {
        "end_ts": end,
        "hours": (close_ts - end) / 3600,
        "vol": vol,
        "mean": dollar_field(candle.get("price") or {}, "mean"),
        "bid_avg": None if q is None else q["bid_avg"],
        "bid_min": None if q is None else q["bid_min"],
        "spread_close": None if q is None else q["spread_close"],
        "spread_avg": None if q is None else q["spread_avg"],
        "spread_wider": None if q is None else q["spread_wider"],
        "two_sided": q is not None,
        "bid_close": dollar_field(candle.get("yes_bid"), "close"),
        "ask_close": dollar_field(candle.get("yes_ask"), "close"),
    }
