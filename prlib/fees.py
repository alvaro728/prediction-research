"""Kalshi trading fees, per the fee schedule effective 7 July 2026.

  taker fee = round_up(M_taker * 0.07   * C * P * (1 - P))
  maker fee = round_up(M_maker * 0.0175 * C * P * (1 - P))

M_taker defaults to 1 and M_maker to 0 unless the series is listed in the
schedule's non-standard table (the API's series `fee_type` says
`quadratic` = no maker fee, `quadratic_with_maker_fees` = maker fee applies,
and `fee_multiplier` gives M). Event-level overrides can exist.

Rounding: balances are aligned to $0.0001 for direct Kalshi members and $0.01
for FCM-cleared (broker) accounts (docs: getting_started/fee_rounding). The
research plan's table rounds to whole cents, which is the conservative case.
"""
from __future__ import annotations

import math

TAKER_RATE = 0.07
MAKER_RATE = 0.0175
DIRECT = 0.0001  # direct member balance precision, dollars
CENT = 0.01      # FCM-cleared precision, dollars


def _round_up(x: float, precision: float) -> float:
    # small epsilon so 0.2100000001 from float error does not jump a tick
    return math.ceil(x / precision - 1e-9) * precision


def taker_fee(price: float, contracts: float, multiplier: float = 1.0, precision: float = CENT) -> float:
    """Fee in dollars for an order that takes `contracts` at `price` (0-1)."""
    if multiplier == 0:
        return 0.0
    return round(_round_up(multiplier * TAKER_RATE * contracts * price * (1 - price), precision), 6)


def maker_fee(price: float, contracts: float, multiplier: float = 0.0, precision: float = CENT) -> float:
    if multiplier == 0:
        return 0.0
    return round(_round_up(multiplier * MAKER_RATE * contracts * price * (1 - price), precision), 6)


def fee_per_contract(price: float, contracts: float = 100, maker: bool = False,
                     multiplier: float | None = None, precision: float = CENT) -> float:
    if maker:
        m = 0.0 if multiplier is None else multiplier
        return maker_fee(price, contracts, m, precision) / contracts
    m = 1.0 if multiplier is None else multiplier
    return taker_fee(price, contracts, m, precision) / contracts


def breakeven(price: float, contracts: float = 100, precision: float = CENT) -> dict:
    """Taker economics of buying `contracts` at `price` and holding to settlement."""
    fee = taker_fee(price, contracts, precision=precision)
    fpc = fee / contracts
    win = 1 - price - fpc          # net win per contract if it settles in our favour
    loss = price + fpc             # net loss per contract if it does not
    return {
        "price": price,
        "fee_per_100": fee * 100 / contracts,
        "net_win_per_contract": win,
        "breakeven_prob": price + fpc,
        "wins_to_cover_one_loss": math.ceil(loss / win - 1e-9) if win > 0 else math.inf,
    }


def series_multipliers(series: dict) -> tuple[float, float]:
    """(taker_multiplier, maker_multiplier) from an API series object."""
    ft = (series or {}).get("fee_type") or "quadratic"
    m = float((series or {}).get("fee_multiplier") or 1.0)
    if ft == "flat":
        return m, 0.0
    maker = m if "maker" in ft else 0.0
    return m, maker
