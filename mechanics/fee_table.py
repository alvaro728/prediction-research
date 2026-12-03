"""Print the taker break-even table used in the mechanics note and the plan.

  python -m mechanics.fee_table
  python -m mechanics.fee_table --prices 0.93,0.96,0.975 --contracts 25
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prlib.fees import CENT, DIRECT, breakeven  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prices", default="0.50,0.90,0.95,0.97,0.98,0.99")
    ap.add_argument("--contracts", type=float, default=100)
    a = ap.parse_args()
    print(f"{'price':>6} {'rounding':>8} {'fee/100':>8} {'net win c':>9} {'breakeven %':>11} {'wins/loss':>9}")
    for p in (float(x) for x in a.prices.split(",")):
        for prec, name in ((CENT, "cent"), (DIRECT, "direct")):
            b = breakeven(p, a.contracts, prec)
            print(f"{p:6.3f} {name:>8} {b['fee_per_100']:8.4f} {b['net_win_per_contract'] * 100:9.3f}"
                  f" {b['breakeven_prob'] * 100:11.3f} {b['wins_to_cover_one_loss']:9}")


if __name__ == "__main__":
    main()
