"""Fair value for a Kalshi 15-minute crypto market during its settlement window (H1).

Rule (Kalshi crypto help page, and each market's rules_primary): the market
resolves YES if the simple average of the 60 one-second CF Benchmarks RTI
values before close is at least the strike, where the strike (floor_strike)
is the same 60-second average taken before the window opened.

With m ticks still to come and the rest already observed:

    final = (observed_sum + sum_{i=1..m} S_i) / 60

Model the index as arithmetic Brownian motion with per-second volatility
sigma (dollars). The mean of the next m one-second ticks has variance
sigma^2 * (m+1)(2m+1)/(6m). Before the window starts (tau seconds early)
add tau * sigma^2. That gives a normal approximation for `final`.

This is a deliberately simple baseline. Fat tails and jumps make it
overconfident close to the strike, which is why the H1 kill rule is judged on
realized outcomes, not on this model's numbers.
"""
from __future__ import annotations

import math
from statistics import pstdev

WINDOW = 60  # ticks in the settlement average


def phi(z: float) -> float:
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def final_average_dist(spot: float, sigma: float, secs_to_close: float,
                       observed_sum: float = 0.0, n_observed: int | None = None) -> tuple[float, float]:
    """Mean and standard deviation of the settlement average."""
    s = max(0.0, secs_to_close)
    if s > WINDOW:
        tau, m, obs_sum, n_obs = s - WINDOW, WINDOW, 0.0, 0
    else:
        m = int(math.ceil(s - 1e-9))
        n_obs = WINDOW - m if n_observed is None else n_observed
        m = WINDOW - n_obs
        tau, obs_sum = 0.0, observed_sum
    if m <= 0:
        return obs_sum / WINDOW, 0.0
    var_future_mean = sigma**2 * (tau + (m + 1) * (2 * m + 1) / (6 * m))
    mean = (obs_sum + m * spot) / WINDOW
    sd = (m / WINDOW) * math.sqrt(var_future_mean)
    return mean, sd


def fair_yes(strike: float, spot: float, sigma: float, secs_to_close: float,
             observed_sum: float = 0.0, n_observed: int | None = None,
             strike_type: str = "greater_or_equal") -> float:
    mean, sd = final_average_dist(spot, sigma, secs_to_close, observed_sum, n_observed)
    if sd <= 0:
        above = mean >= strike if strike_type == "greater_or_equal" else mean > strike
        return 1.0 if above else 0.0
    p = phi((mean - strike) / sd)
    return p if strike_type in ("greater_or_equal", "greater") else 1 - p


def sigma_per_second(prices: list[float]) -> float:
    """Per-second volatility (dollars) from a list of 1-second-spaced prices."""
    diffs = [b - a for a, b in zip(prices, prices[1:])]
    if len(diffs) < 10:
        return float("nan")
    return pstdev(diffs)
