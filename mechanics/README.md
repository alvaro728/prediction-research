# Mechanics note: fees, order types, settlement

Workstream 2. Checked 3 December 2026 against Kalshi's [fee schedule PDF](https://kalshi.com/docs/kalshi-fee-schedule.pdf) (effective 7 July 2026), the [fee rounding docs](https://docs.kalshi.com/getting_started/fee_rounding), the [crypto markets help page](https://help.kalshi.com/markets/popular-markets/crypto-markets) and the live API. Re-check before sizing anything: fees and multipliers change by series and by event.

## 1. Fees

```
taker fee = round_up(M_taker × 0.07   × C × P × (1 − P))
maker fee = round_up(M_maker × 0.0175 × C × P × (1 − P))
```

P is the price in dollars, C the number of contracts. M_taker is 1 and M_maker is 0 unless the series is in the schedule's non-standard table. Cancelling a resting order is free.

How to read the multiplier for any series from the API (`GET /series/{ticker}`):

| `fee_type` | Meaning |
|---|---|
| `quadratic` | taker formula with `fee_multiplier`; no maker fee |
| `quadratic_with_maker_fees` | taker and maker formulas both apply |
| `flat` | see schedule |

Events can override the series (`GET /events/{ticker}/fee_changes`). `prlib/fees.py` implements all of this; `series_multipliers()` reads it from the API object.

**Open question answered.** The 15-minute crypto series (`KXBTC15M`, `KXETH15M` and the rest) return `fee_type: quadratic` and `fee_multiplier: 1`, and none of them is in the schedule's maker-fee table. So resting orders pay no fee there, and takers pay the standard 0.07 formula.

Series that do charge makers include `KXCPI`, `KXFED`, `KXPAYROLLS`, `KXU3`, `KXGDP` and most of the big sports series (`KXNFLGAME`, `KXNBA`, `KXMLBGAME`, …). That matters for H3 and H7. Combos (`KXMVE`) carry a taker multiplier of 2.

### Rounding

Balances are aligned after every fill: to $0.0001 for direct Kalshi members and to $0.01 for accounts cleared through a broker (FCM). An order accumulates its rounding across fills and rebates the excess. Your plan's table rounds to whole cents, which is the conservative case. Both are below.

**Small orders pay a lot more per contract under cent rounding.** One contract at 97¢ pays a 1¢ fee with cent rounding, about a third of the 3¢ upside, against 0.21¢ with direct rounding. Size the H1 paper trades at the depth you would actually trade.

## 2. Worked fee examples (taker, 100 contracts)

| Buy at | Fee per 100 (cent rounding) | Fee per 100 (direct) | Net win per contract | Break-even probability | Wins to cover one loss |
|---|---|---|---|---|---|
| 50¢ | $1.75 | $1.75 | 48.25¢ | 51.75% | 2 |
| 90¢ | $0.63 | $0.63 | 9.37¢ | 90.63% | 10 |
| 95¢ | $0.34 | $0.3325 | 4.66¢ | 95.34% | 21 |
| 97¢ | $0.21 | $0.2037 | 2.79¢ | 97.21% | 35 |
| 98¢ | $0.14 | $0.1372 | 1.86¢ | 98.14% | 53 |
| 99¢ | $0.07 | $0.0693 | 0.93¢ | 99.07% | 107 |

Regenerate with `python -m mechanics.fee_table`. The 95/97/98¢ rows match the plan.

Maker example: 100 contracts resting at 50¢ in a maker-fee series costs 0.0175 × 100 × 0.25 = $0.4375, rounded up to $0.44. In a `quadratic` series it costs nothing.

## 3. Order book and price grid

- The book lists bids only, for YES and for NO. A NO bid at p is a YES ask at 1 − p. `prlib/book.py` converts this.
- The 15-minute crypto markets use `price_level_structure: tapered_deci_cent`: 0.1¢ ticks below 10¢ and above 90¢, 1¢ ticks in between. So H1 trades can happen at 97.3¢, not only 97¢ or 98¢.
- Contract counts are fractional in the API (`count_fp`, `*_size_fp`).
- Market data is public. Order books over REST give the current state only; there is no historical depth. The WebSocket `orderbook_delta` channel needs an API key even for public data.

## 4. Settlement rules for the three market families we test first

**15-minute crypto (H1).** Each market's `rules_primary` reads, for BTC: YES if the simple average of the sixty seconds of CF Benchmarks' BRTI before close is at least the simple average of the sixty seconds before open. The strike shown as `floor_strike` is that opening average, and the closing average is published as `expiration_value` (which then becomes the next window's strike). The WebSocket `cfbenchmarks_value` channel carries the index about once per second plus Kalshi's own running final-minute average (`last_60s_windowed_average_15min`, window size 1 to 60). The `cfbenchmarks_value_5hz` channel covers BTC, ETH, SOL, XRP and DOGE. Historical index values are available through Kalshi's CF Benchmarks REST passthrough, which needs a key and an account entitlement.

**Mutually exclusive outcome sets (H4).** Events flag `mutually_exclusive: true`. That guarantees at most one YES; it does not guarantee exactly one. Buying every NO is riskless when the YES bids sum above $1 plus fees. Buying every YES is riskless only if the set is also exhaustive, which has to be read in the rules. Many sets are not exhaustive (primary fields that leave out candidates, "which state becomes the 51st", and so on).

**Nested thresholds (H5).** One-sided thresholds have `strike_type` `greater`/`greater_or_equal` with only `floor_strike` set, or `less`/`less_or_equal` with only `cap_strike` set. Markets with both strikes set are range buckets even when `strike_type` says `less`. Ladders have to be grouped by `custom_strike` (team, player, city) and close time. Without that, the first scan flagged 45,000 false conflicts, such as Cincinnati spreads against Cleveland spreads or one city's rain market against another's.

## 5. Position limits and other rules to confirm

- Per-member position limits are set per contract in its product certification (`contract_url` on the series). Check the crypto certification before sizing H1.
- Series carry `additional_prohibitions`, for example no trading with material non-public information or as an employee of a source agency.
- Rate limits: authenticated Basic tier is 200 read tokens per second, and most calls cost 10. Unauthenticated limits are separate and undocumented, so the scripts default to about 8 requests per second.
