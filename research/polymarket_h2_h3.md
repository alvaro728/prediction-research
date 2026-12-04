# Polymarket cross-check of H2 and H3 (with trader identity)

Run 4 December 2026. Phase 1 of `docs/polymarket-plan.md`. Code: `polymarket/` (`build.py`, `analyze.py`). Full output: `data/polymarket/derived/h2_h3_2026-01-01_2026-02-28.json`.

Polymarket evidence does not pass or kill a Kalshi hypothesis (plan rule). It tells us how big the effect is on a larger, more competitive venue and who captures it.

## Sample

- Source: [Akey, Gregoire, Harvie and Martineau Polymarket user dataset](https://huggingface.co/datasets/vgregoire/polymarket-users), `trades` partitions for 1 Jan to 28 Feb 2026 (59 days), read one day at a time and deleted after filtering. Cite [the paper](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=6443103) (CC-BY 4.0).
- 51.0 million fills with a side priced under 10c, in 200,520 markets, from 197,870 maker wallets. 6.8 billion contracts.
- Dropped: fills in markets still unresolved at the dataset end (29 Mar 2026) and self-trades (maker = taker). This tilts the sample towards short-dated markets: 67% of the H3 fills came in the last hour before expiry, mostly crypto Up/Down windows.
- Every fill is rewritten from the taker's side (selling token A at p = buying its complement at 1 - p). Check: when one taker order fills against makers on both tokens, the rewritten taker price is identical across fills (93% within 2c), while raw prices differ by a median 52c. So `taker_bought` means the taker bought the row's token.

## Fees

Before 30 Mar 2026 polymarket.com charged takers only on 15-minute crypto (from 5 Jan), 5-minute crypto (from 12 Feb) and new NCAAB and Serie A markets (from 18 Feb), with fee = C x p x feeRate x (p(1-p))^exponent: 0.25 and 2 for crypto, 0.0175 and 1 for sports ([Polymarket changelog](https://docs.polymarket.com/changelog/predictions); [maker rebates docs mirror](https://github.com/ank1015/polymarket-collector/blob/main/docs/developers/market-makers/maker-rebates-program.md)). Makers never pay. The dataset's `has_fee` flag marks February 15-minute crypto markets as fee-free, so the rules are applied by date instead, charging every crypto Up/Down market from 5 Jan and every sports market from 18 Feb (overstates taker fees slightly). At these prices fees are negligible: 0.003c per contract on average. Maker rebates are ignored.

## H2: are cheap contracts overpriced?

| Slice | Markets | Avg price | Paid out | Gap (price - payout) | 95% CI |
|---|---|---|---|---|---|
| All under 10c | 200,520 | 1.58c | 1.53c | +0.06c | -0.42 to +0.39 |
| 0-2c | 196,922 | 0.41c | 0.27c | +0.14c | +0.01 to +0.24 |
| 2-5c | 164,414 | 3.00c | 2.81c | +0.19c | -0.80 to +0.93 |
| 5-10c | 123,178 | 7.06c | 7.65c | -0.59c | -2.61 to +1.09 |
| Finance | 6,583 | 1.26c | 0.37c | +0.88c | +0.31 to +1.61 |
| January | 92,334 | 1.50c | 1.27c | +0.23c | -0.11 to +0.51 |
| February | 114,719 | 1.67c | 1.79c | -0.11c | -1.01 to +0.47 |

Kalshi comparison: +1.97c gap at a 3.26c average price (CI +0.77 to +2.82), inside costs of 2.22c.

Reading: Polymarket longshots are close to fairly priced in early 2026. The only clear bias is in Finance markets, and in the 0-2c band, where it is a fraction of a cent.

## H3: do makers who sell longshots earn?

Maker sells the cheap side to a taker buying it; maker P&L = price - payout, held to settlement.

| Slice | Markets | Avg price | Maker P&L per contract | 95% CI |
|---|---|---|---|---|
| All | 139,311 | 1.45c | +0.22c | -0.16 to +0.53 |
| January | 59,285 | 1.36c | +0.34c | +0.06 to +0.61 |
| February | 83,813 | 1.54c | +0.09c | -0.68 to +0.63 |
| 0-2c | 134,556 | 0.37c | +0.19c | +0.09 to +0.26 |
| 2-5c (Kalshi's price range) | 76,656 | 3.18c | +0.66c | -0.65 to +1.54 |
| 5-10c | 85,447 | 7.31c | -0.01c | -2.11 to +1.69 |
| Finance | 5,433 | 1.28c | +1.00c | +0.38 to +1.89 |
| Sports | 68,003 | 1.19c | +0.24c | -0.01 to +0.46 |
| Crypto | 50,127 | 1.92c | -0.02c | -0.45 to +0.28 |
| Under 1 hour to expiry | 102,667 | 1.52c | +0.20c | -0.24 to +0.48 |
| 7+ days to expiry | 10,787 | 1.36c | +0.64c | -0.03 to +1.15 |

Takers buying these longshots lost 0.22c per contract after fees. Over the two months that is about $8.4M from takers to makers on 3.8 billion contracts.

Mirror case: makers who bought the cheap side from takers selling it also earned, +0.15c (CI -0.23 to +0.67). Makers come out ahead on both sides at extreme prices, so most of what H3 measures here looks like spread capture, not a longshot-specific bias. Finance is the exception: makers who bought Finance longshots lost 0.74c (CI -1.34 to -0.17), consistent with Finance longshots really being overpriced.

Kalshi comparison: +2.05c (CI +0.82 to +2.98). In the same 2-5c band Polymarket gives +0.66c, about a third. The two intervals overlap between +0.82c and +1.54c, so the venues are not yet shown to differ.

## Who captures it

141,257 wallets were makers on the H3 side. Ranked by contracts:

| Makers | Share of contracts | Maker P&L | Per contract | Share profitable |
|---|---|---|---|---|
| Top 10 | 11% | $0.70M | +0.17c | 90% |
| 11-100 | 26% | $1.04M | +0.11c | 73% |
| 101-1,000 | 35% | $5.20M | +0.39c | 81% |
| The other 140,257 | 29% | $1.48M | +0.14c | 85% |

- The edge is not held by a few large market makers. The biggest per-contract returns sit in the 101st to 1,000th largest makers, and the long tail of small wallets also earns a little.
- "Share profitable" flatters small wallets: selling a 1c longshot wins 99 times in 100, so a wallet with few fills is usually up. Among the 20,039 makers active in 20+ markets, 60% were profitable and the median earned +0.28c per contract.
- Tails are fat: the 10 best wallets made $1.87M and the 10 worst lost $2.47M. One longshot hitting costs about 99c per contract.

## What this means for the Kalshi tests

1. H3 on Kalshi stays the lead, but with a lower prior. The same trade earns about a third as much on Polymarket, and its sign flipped between January and February. The Kalshi +2.05c needs the full 2025-26 pull and the resting-order fill simulation before anyone sizes it.
2. A question worth answering: why would makers earn three times more on Kalshi? Candidates are wider quoted spreads at extreme prices, fewer competing makers, or our small, near-expiry sample. Measuring the Kalshi longshot spread from recorded order books settles it.
3. H2 looks weaker still. On Polymarket the gap is about zero, so the Kalshi gap is more likely noise or a Kalshi-specific feature than a general bias.
4. New lead for an open slot: Finance longshots are overpriced on Polymarket (gap +0.88c, maker +1.00c, both intervals above zero). The matching Kalshi markets are its Financials series (index and currency ranges). Check each series' `fee_type` first, since some Kalshi series charge makers. Added as H11.

## Limits

- Excludes markets unresolved by 29 Mar 2026, so long-dated markets are under-represented.
- Maker P&L assumes holding to settlement at the fill price. It ignores hedging, rebates and the orders a resting quote would miss.
- Wash trading is not filtered beyond maker = taker.
- Categories are the dataset's classifier labels, not Kalshi's.

Reproduce:

```bash
python -m polymarket.build --start 2026-01-01 --end 2026-02-28   # ~3 s per day, deletes raw files
python -m polymarket.analyze --start 2026-01-01 --end 2026-02-28 # ~75 s, 8 GB RAM is enough
```
