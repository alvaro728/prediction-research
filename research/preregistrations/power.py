"""Power and operating-characteristic tables for the H11, H12 and H13 pre-registrations.

Uses no market data, prices, trades or outcomes. Event counts passed into the
Gate 2 table are ticker-date census inputs, not fills. The formulas use only
the assumptions printed below.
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


def h11() -> None:
    print("\nH11: minimum detectable mean P&L (cents per filled contract), one-sided alpha 0.05, power 0.80")
    print("Longshot sigma: at a YES price p, a NO contract's P&L SD is sqrt(p*(1-p)) dollars if p is the true probability.")
    print("p=0.05 -> 0.22; p=0.10 -> 0.30. Working sigma = 0.25. m = filled contracts per event; rho = within-event correlation.")
    events = (10, 20, 40, 80, 150, 400)
    print(f"{'rho':>5} {'m':>3} " + " ".join(f"{e:>7}" for e in events) + "   <- events with a fill")
    for rho in (0.2, 0.4):
        for m in (3, 8):
            print(f"{rho:5.1f} {m:3d} " + " ".join(f"{mde_cents(e, m, rho, sigma=0.25):7.1f}" for e in events))
    print("Events with a fill needed for 1c (m = 8, rho = 0.4, sigma = 0.25):", events_needed(1, 8, 0.4, sigma=0.25))
    print("Same at sigma = 0.30:", events_needed(1, 8, 0.4, sigma=0.30))


def h12_gate2() -> None:
    """Filled events by 3 January 2027, and the MDE those fills can see.

    Census inputs, 6 December 2026, public event tickers only (no prices or trades):
    non-duration Mentions series, date taken from the YYMONDD code in the event ticker.
    159 tickers had no such code and are excluded, so these are lower bounds.
    343 settled events fall on 7 Oct through 6 Dec 2026 (retrospective pool).
    That count is the research lead's stage-1 dry run against da0ca67, metadata only.
    The earlier 344 did not require settled status.
    22 dated events fall on 7 Dec 2026 through 3 Jan 2027 (prospective pool).
    Fill rates are assumptions, not measured fill rates.
    """
    retro, upcoming = 343, 22
    print("\nH12 Gate 2 (3 Jan 2027): filled events and MDE in cents")
    print(f"retrospective dated events={retro}; prospective dated events={upcoming}")
    print("fill rate is the assumed share of events with at least one fill; m and rho as in the H12 table; sigma=0.45")
    print(f"{'arm':<6} {'fill':>5} {'filled':>7} {'MDE rho0.2 m5':>14} {'MDE rho0.4 m3':>14}")
    for rate in (0.25, 0.50, 0.75):
        for arm, n in (("R", retro), ("P", upcoming)):
            filled = math.floor(n * rate + 1e-9)
            if filled < 1:
                print(f"{arm:<6} {rate:5.2f} {filled:7d} {'n/a':>14} {'n/a':>14}")
                continue
            print(
                f"{arm:<6} {rate:5.2f} {filled:7d} "
                f"{mde_cents(filled, 5, 0.2):14.1f} {mde_cents(filled, 3, 0.4):14.1f}"
            )


def h13() -> None:
    print("\nH13: chance the weekly-count kill rule fires, if true episodes arrive as Poisson(lambda) per week")
    print(f"{'lambda':>7} {'P(week<5)':>10} {'P(>=3 of 4 weeks <5)':>22} {'P(4-week total <20)':>20}")
    for lam in (2, 3, 4, 5, 6, 8, 10, 15):
        p = pois_cdf(4, lam)
        three_of_four = 4 * p**3 * (1 - p) + p**4
        print(f"{lam:7d} {p:10.3f} {three_of_four:22.3f} {pois_cdf(19, 4 * lam):20.3f}")


if __name__ == "__main__":
    h11()
    h12()
    h12_gate2()
    h13()
