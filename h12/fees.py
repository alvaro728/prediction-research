"""Maker fee for a resting NO bid, per Kalshi's schedule effective 7 July 2026.

  maker fee = round_up(M_maker * 0.0175 * C * P * (1 - P))

Delegates to `prlib.fees` (one implementation of the schedule). M_maker is zero unless the series' API
`fee_type` carries maker fees (`quadratic_with_maker_fees`), then it is `fee_multiplier`. The pre-registration
(section 6) registers a maker fee of 0 because all 502 Mentions series were `quadratic` on 6 Dec 2026; the
universe builder excludes any series or event that is not, so this function returns 0 for every market in the
frozen universe. It is still applied per market, so a schedule change shows up as a logged nonzero fee.

C is one contract. Rounding up to a whole cent on one contract is the conservative case (prlib.fees.CENT). Which
precision the pre-registration wants is open (config.fee_precision).
"""
from __future__ import annotations

from prlib.fees import CENT, DIRECT, maker_fee, series_multipliers

from .config import MICRO

PRECISION = {"cent": CENT, "direct": DIRECT}


def maker_fee_micro(q_micro: int, fee_type: str | None, fee_multiplier: float | None, precision: str) -> int:
    """Fee in micro-dollars for one contract bought at NO price q_micro (micro-dollars)."""
    if not 0 < q_micro < MICRO:
        raise ValueError(f"NO price out of range: {q_micro}")
    _, m_maker = series_multipliers({"fee_type": fee_type, "fee_multiplier": fee_multiplier})
    return int(round(maker_fee(q_micro / MICRO, 1, m_maker, PRECISION[precision]) * MICRO))
