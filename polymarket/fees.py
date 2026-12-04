"""polymarket.com taker fees in force for fills between 5 Jan and 29 Mar 2026.

fee = C * p * feeRate * (p * (1 - p)) ** exponent
  15-minute and 5-minute crypto (from 5 Jan / 12 Feb 2026): feeRate 0.25, exponent 2
  new NCAAB and Serie A markets (from 18 Feb 2026):         feeRate 0.0175, exponent 1
All other markets were fee-free until 30 Mar 2026. Makers never pay fees; they
receive a rebate (20% crypto, 25% sports) that we ignore, which is conservative.
Sources: docs.polymarket.com/changelog/predictions and the maker-rebates docs.
The dataset's markets.has_fee flag says which markets charged a taker fee.
"""
CRYPTO = (0.25, 2)
SPORTS = (0.0175, 1)


def taker_fee_per_share(p, category, has_fee):
    """Vectorised for numpy/polars-like inputs is done by the caller; scalar here."""
    if not has_fee:
        return 0.0
    rate, exp = CRYPTO if category == "Crypto" else SPORTS
    return p * rate * (p * (1 - p)) ** exp
