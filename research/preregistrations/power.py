"""Power and operating-characteristic tables for the H12 and H13 pre-registrations.

Uses no market data and no outcomes: only the assumptions printed below.
Run: python3 research/preregistrations/power.py
"""
from __future__ import annotations

import math
from statistics import NormalDist

N = NormalDist()
Z = N.inv_cdf(0.95) + N.inv_cdf(0.80)  # one-sided alpha 0.05, power 0.80


def mde_cents(events: int, per_event: int, rho: float, sigma: float = 0.45) -> float:
    """Minimum detectable mean P&L per contract, in cents, with event clustering.

    sigma: SD of one contract's P&L in dollars (binary payoff, price 20c to 80c gives 0.40 to 0.50).
    Design effect = 1 + (m - 1) * rho for m filled contracts per event and intra-event correlation rho.
    """
    de = 1 + (per_event - 1) * rho
    n_eff = events * per_event / de
    return 100 * Z * sigma / math.sqrt(n_eff)


def events_needed(mde_c: float, per_event: int, rho: float, sigma: float = 0.45) -> int:
    de = 1 + (per_event - 1) * rho
    n_eff = (Z * sigma / (mde_c / 100)) ** 2
    return math.ceil(n_eff * de / per_event)


def pois_cdf(k: int, lam: float) -> float:
    return sum(math.exp(-lam) * lam**i / math.factorial(i) for i in range(k + 1))


def h12() -> None:
    print("H12: minimum detectable mean P&L (cents per filled contract), one-sided alpha 0.05, power 0.80")
    print("sigma = 0.45 dollars per contract; m = filled contracts per event; rho = within-event correlation")
    events = (100, 150, 250, 450, 600, 1000)
    print(f"{'rho':>5} {'m':>3} " + " ".join(f"{e:>7}" for e in events) + "   <- events with a fill")
    for rho in (0.1, 0.2, 0.4):
        for m in (3, 5, 10):
            print(f"{rho:5.1f} {m:3d} " + " ".join(f"{mde_cents(e, m, rho):7.1f}" for e in events))
    print("\nEvents with a fill needed for a target MDE (m = 5, rho = 0.2)")
    for t in (5, 3, 2):
        print(f"  {t}c -> {events_needed(t, 5, 0.2)} events")


def h13() -> None:
    print("\nH13: chance the weekly-count kill rule fires, if true episodes arrive as Poisson(lambda) per week")
    print(f"{'lambda':>7} {'P(week<5)':>10} {'P(>=3 of 4 weeks <5)':>22} {'P(4-week total <20)':>20}")
    for lam in (2, 3, 4, 5, 6, 8, 10, 15):
        p = pois_cdf(4, lam)
        three_of_four = 4 * p**3 * (1 - p) + p**4
        print(f"{lam:7d} {p:10.3f} {three_of_four:22.3f} {pois_cdf(19, 4 * lam):20.3f}")


if __name__ == "__main__":
    h12()
    h13()
