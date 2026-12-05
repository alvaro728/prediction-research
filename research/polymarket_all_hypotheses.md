# Polymarket pass over every hypothesis (H1 to H11)

Run 4 December 2026 on Polymarket fills from 1 January to 28 February 2026. Code: `polymarket/build_full.py` (second download pass) and `polymarket/full.py` (one function per test). Full outputs: `data/polymarket/derived/full/<test>.json`. H2 and H3 headline numbers are in `research/polymarket_h2_h3.md`; this note adds the rest.

Ground rule: Polymarket results are evidence about mechanics. They do not pass or kill a Kalshi hypothesis. "Kill-consistent" below means the Kalshi kill rule would fire if Kalshi behaved the same way.

## Data and method

- Source: [Akey, Gregoire, Harvie and Martineau Polymarket user dataset](https://huggingface.co/datasets/vgregoire/polymarket-users) (CC-BY 4.0; cite [the paper](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=6443103)). All 59 daily trade files were downloaded again, filtered and deleted.
- Kept: every fill in crypto Up/Down windows (161M fills, 43,874 markets), every fill in weather markets (2.2M fills), every fill in a 1-in-25 sample of other markets (2.4M fills; 6,125 of them settled), and one-minute bars for multi-market events (lowest price a taker paid for each side, 21M bars). Self-trades and unsettled markets were dropped.
- Prices are restated for outcome 0 of each market (Yes, Up or the first team), so a taker buying outcome 1 at p is a taker selling outcome 0 at 1 - p.
- Fees before 30 March 2026: takers paid only on 15-minute crypto (from 5 January), 5-minute crypto (from 12 February) and some sports, with fee = C x p x 0.25 x (p(1-p))^2 for crypto ([Polymarket changelog](https://docs.polymarket.com/changelog/predictions)). Makers paid nothing; rebates are ignored.
- Intervals are 95% bootstraps that resample whole markets (or windows, or city-days), n = 2000, seed 7, with clusters in a fixed order.
- Kalshi side of H6: archived KXBTC15M markets and trades from the Kalshi historical endpoints (read-only key).

## Summary

| H | Testable on Polymarket? | Polymarket result | Kalshi so far | What it means |
|---|---|---|---|---|
| H1 final-minute crypto | Yes | 15-min windows: taker buys at 90c+ in the final 60 s lose 1.19c per contract (CI -1.99 to -0.54), last 10 s -0.77c (-1.40 to -0.14) | -0.59c (CI -1.74 to +0.35); last 10 s +0.71c on 37 windows | Kill-consistent. The last-10-seconds hope does not show up on 8,774 windows |
| H2 longshot bias | Yes | Curve within about 1c of the diagonal from 0 to 99c; under-10c gap +0.06c | Gap 1.97c inside 2.22c costs | Kill-consistent outside Finance |
| H3 resting NO on longshots | Yes, with a quote proxy | Actual makers +0.22c; a simulated resting offer that fills only on trade-through loses 0.2c to 2.0c per fill | +2.05c trade-based; no quote simulation yet | Kill-consistent: fills that need a trade-through arrive just before adverse moves |
| H4 sum of asks under $1 | Only as an upper bound | 0.9 (Yes side) and 1.9 (No side) flags a week at 1c+ and $50+, before removing artifacts | Nothing worth $1 at top of book | Kill-consistent (rule: under 5 a week). Trade prices are not asks here; see below |
| H5 strike ladders | Yes, as an upper bound | 0.24 flags a week at 1c+ and $50+; Yes prices out of order in 0.13% of checks | No flag worth $1 | Kill-consistent |
| H6 Kalshi vs Polymarket | Yes, for BTC 15-min | 10.6% of 198 matched windows settled differently; cross-venue baskets that looked 6.8c cheap earned +0.12c (CI -5.37 to +5.68) after settlement | Not run | Kill-consistent: gaps are explained by different settlement indices |
| H7 nowcasts before releases | No | Under 30 CPI, payrolls and Fed events in two months and no archived nowcasts | Not run | Needs Kalshi history and archived nowcasts |
| H8 95-99c yield | Yes | +0.00c per contract overall (CI -0.36 to +0.25); best bucket (30+ days) +0.75c, about 1.5% a year | Not run | Kill-consistent: the loss rate eats the yield except on long-dated contracts, where it is below cash |
| H9 two-sided quoting | Yes | Loses 3.2c to 5.7c per filled contract hourly, 2.6c to 4.1c re-quoting every 5 minutes; -1.1c to -1.5c outside sports | Not run | Kill-consistent for a naive fair value |
| H10 weather vs forecasts | Yes, on 14 cities | Day-ahead forecast model is worse than the market (Brier 0.099 vs 0.076, 362 city-days); trading it loses about 1.4c to 1.6c | Not run | Kill-consistent |
| H11 Finance longshots | Yes | Maker +1.00c (CI +0.37 to +1.85), concentrated in macro and Fed markets (+1.19c, CI +0.54 to +2.65); index, FX and stock ranges are not significant | Not run | Supports testing H11 on Kalshi, but on macro and Fed series, not index or currency ranges |

## H1: final 60 seconds of crypto Up/Down windows

Taker buys of the leading side at 90c or more; P&L = payout - price - fee, clustered by window. Window length comes from the question text ("5:15PM-5:30PM ET"); `expiration_time` is the window end.

| Slice | Windows | P&L per contract | 95% CI |
|---|---|---|---|
| 15-min, final 60 s | 17,390 | -1.19c | -1.99 to -0.54 |
| 15-min, last 10 s | 8,774 | -0.77c | -1.40 to -0.14 |
| 15-min, 10 to 60 s | 16,648 | -1.29c | -2.23 to -0.49 |
| 15-min, BTC only, final 60 s | 4,370 | -1.97c | -3.22 to -0.85 |
| 15-min, BTC only, last 10 s | 2,218 | -1.12c | -2.15 to -0.16 |
| 15-min, 90-95c | 7,068 | -2.97c | -4.84 to -1.30 |
| 15-min, 95-99.9c | 16,824 | -1.03c | -1.84 to -0.38 |
| 5-min, final 60 s | 11,821 | -0.61c | -1.08 to -0.17 |
| Hourly, final 60 s | 2,983 | -0.04c | -0.62 to +0.43 |

- Realised loss rate in the final minute: 3.2% for 15-min and 5-min windows. Fees average 0.02c per contract at these prices, so the loss is not a fee effect.
- By time left in 15-min windows: earlier than 5 minutes -0.11c, 1 to 5 minutes -0.34c, 10 to 60 s -1.29c, last 10 s -0.77c, after the window end (before close) -0.38c. The final minute is the worst place to buy the favourite.
- Ethereum is the only coin near zero (+0.30c, CI -0.14 to +0.67).
- Kalshi: -0.59c on 472 BTC windows (CI -1.74 to +0.35) and +0.71c in the last 10 s on 37 windows. Polymarket's last 10 s on 2,218 BTC windows is -1.12c, so the Kalshi +0.71c is most likely noise.

## H2: full calibration curve

All fills, both tokens, by price bucket (`data/polymarket/derived/full/h2_curve.json`, chart `research/figures/polymarket_calibration.png`).

| Price bucket | Avg price | Paid out | Gap | 95% CI |
|---|---|---|---|---|
| 0-2c | 0.41c | 0.27c | +0.14c | +0.00 to +0.24 |
| 2-5c | 3.00c | 2.81c | +0.19c | -0.83 to +0.93 |
| 5-10c | 7.11c | 7.73c | -0.62c | -2.66 to +1.07 |
| 10-20c | 14.87c | 18.42c | -3.55c | -9.01 to +0.36 |
| 40-50c | 45.40c | 47.20c | -1.80c | -3.30 to -0.27 |
| 50-60c | 53.17c | 51.70c | +1.47c | +0.29 to +2.74 |
| 80-90c | 84.51c | 80.98c | +3.53c | -0.32 to +8.93 |
| 95-98c | 96.42c | 96.76c | -0.34c | -1.21 to +0.85 |
| 98c+ | 99.51c | 99.63c | -0.11c | -0.22 to +0.04 |

Every bucket's gap is within about 2c of zero except two wide-interval buckets. There is no general favourite-longshot bias on Polymarket in early 2026.

## H3: resting-quote proxy

Same 1-in-25 market sample and fair value as H9 (previous traded period's VWAP). When a side is under 10c, offer it at fair value + d. A fill counts only if a taker trades strictly through the offer. One contract per period, held to settlement.

| Re-quote | Offset | Markets | Fills | P&L per fill | 95% CI |
|---|---|---|---|---|---|
| Hourly | 0c | 2,173 | 21,115 | -0.40c | -1.90 to +0.73 |
| Hourly | 1c | 946 | 4,783 | -1.22c | -3.94 to +1.11 |
| Hourly | 2c | 797 | 2,524 | -1.19c | -3.28 to +0.61 |
| 5 minutes | 0c | 3,039 | 63,416 | -0.20c | -1.88 to +0.93 |
| 5 minutes | 1c | 1,661 | 9,696 | -1.38c | -3.90 to +0.58 |
| 5 minutes | 2c | 1,450 | 4,814 | -2.03c | -3.68 to -0.54 |

The trade-based +0.22c that real makers earned does not survive a fill rule that needs a trade-through: those fills come just before the price moves against the seller. This matches the second half of the H3 kill rule. Trade-through is conservative (it ignores fills at our price from queue position), so a real resting order would sit between the two numbers.

## H4: mutually exclusive sets

Sets were identified after the fact: events with 3 or more Yes/No markets, all settled, exactly one Yes (19,414 events, 2,201 of them temperature ladders). Ask proxy = lowest price a taker paid for that side within the minute, counted only when every leg traded in that minute.

| Side | Event-minutes checked | Median sum | Flags at 1c+ | Flags a week at 1c+ and $50+ |
|---|---|---|---|---|
| Buy every Yes (target under $1) | 52,819 | 1.010 | 11,852 | 0.9 |
| Buy every No (target under n - 1) | 69,303 | 2.993 | 20,896 | 1.9 |

These are upper bounds, and most flags are artifacts:

- Polymarket's multi-outcome events link their markets (a No on one can be converted into Yes on the others), so one order can print fills across all legs at once. A typical flag is a bot buying every temperature bucket at 0.1c for the same size within one minute, including the bucket priced at 75c a second earlier.
- "Exactly one Yes" after the fact admits events that were never a partition (player props in one game, for example), where a No-side sum under n - 1 is not an arbitrage.
- Minute bars combine prices from different seconds.

Even with these inflating the count, flags at $50+ run below the kill rule's five a week. Order-book snapshots, not fills, are the right tool here; Hugo's Kalshi scanner already does that.

## H5: strike ladders

"Above $K" markets in one event (2,981 events, 29,049 markets after dropping 4 events whose settled results were out of strike order, a parsing check). A violation is Yes ask at the lower strike + No ask at the next strike up under $1 in the same minute; that pair always pays at least $1.

- 196,745 pair-minutes checked; 729 under $1, 322 at 1c or more (307 separate episodes), 0.24 a week at $50 or more of traded depth, $637 total at traded depth over two months. Finance 201 and Crypto 100 of the 322.
- Yes prices traded out of strike order by more than 1c in 0.13% of checks.
- A first pass flagged $39,707 because "$1B" and "$400M" were parsed as 1 and 400. Strikes now read k, m and b suffixes, with tests.

## H6: Kalshi against Polymarket, BTC 15-minute windows

200 random Polymarket BTC 15-minute windows from 6 January to 28 February, matched to Kalshi KXBTC15M by window end (198 found). Kalshi settles on the CF Benchmarks BRTI and Polymarket on Chainlink BTC/USD, and each venue sets its own starting price.

- Results differed in 21 of 198 windows (10.6%).
- Per-minute VWAPs track closely (correlation 0.96) but differ by 5.4c on average (90th percentile 12.2c); Kalshi is 0.57c lower on average.
- Minute-level ask proxies are badly biased in these fast markets: on one venue, Up + Down sums to 90c (Polymarket) and 92c (Kalshi) at the median, which cannot be a real cost. That version is kept in `h6.json` only as a warning.
- Near-simultaneous version (`h6_sync.json`): at each 10-second mark, the last taker-buy price of each side on each venue within 10 seconds. Same-venue sums are now sane (median 101c Polymarket, 102c Kalshi; under 99c only 3% of the time).
- Cross-venue basket (Yes on one venue + Down/No on the other), net of the Kalshi taker fee (100 lots, rounded up to the cent) and the Polymarket crypto fee: median -2.7c; 1c or better in 23% of snapshots, flagged in 197 of 198 windows, with an expected 6.8c net before settlement.
- After settlement the flagged baskets earned +0.12c per set (CI -5.37 to +5.68); 514 of 5,273 flagged baskets lost both legs. The apparent gaps are what the market charges for the two venues settling on different prices, which is the H6 kill condition.

## H7: not testable here

Polymarket has CPI, payrolls and Fed markets, but January and February 2026 hold fewer than 30 such events, and there is no archive of the nowcasts (Cleveland Fed CPI nowcast, ADP and so on) as they stood the day before each release. The weather half is covered by H10. Test H7 on Kalshi's 2025-26 economics series with archived nowcasts.

## H8: buying 95-99c contracts

Taker buys of the side priced 95c to 99.9c; P&L per contract = payout - price - fee. Annualised = sum of P&L / sum of (price x years to expiry), simple.

| Time to expiry | Markets | Avg price | P&L per contract | 95% CI | Loss rate | Break-even loss rate | Annualised |
|---|---|---|---|---|---|---|---|
| Under 1 hour | 55,091 | 98.45c | -0.32c | -0.62 to -0.05 | 1.86% | 1.55% | n/m |
| 1-24 hours | 55,943 | 99.32c | -0.41c | -0.81 to -0.10 | 1.08% | 0.68% | n/m |
| 1-7 days | 38,557 | 99.13c | -0.80c | -1.75 to -0.09 | 1.67% | 0.87% | -81% |
| 7-30 days | 15,372 | 99.05c | +0.32c | -0.42 to +0.84 | 0.63% | 0.95% | +7.0% |
| 30+ days | 4,589 | 99.19c | +0.75c | +0.51 to +1.02 | 0.06% | 0.81% | +1.5% |
| All | 197,591 | | +0.00c | -0.36 to +0.25 | | | |

"Past expiry" fills (86,830 markets, mostly games after their scheduled start) earn +0.22c (CI -0.06 to +0.42) and are left out of the table. Finance is the only category with a clear positive (+0.55c, CI +0.24 to +0.90). n/m: annualising sub-day holds is not meaningful.

Reading: up to a week out, the realised loss rate beats the break-even rate, so the yield is negative. Beyond 30 days it is positive but about 1.5% a year, below cash.

## H9: quoting both sides

1-in-25 sample of settled markets outside crypto Up/Down and weather (6,125 markets). Each period: bid for outcome 0 at fair value - d and for outcome 1 at (1 - fair value) - d, with fair value = previous period's VWAP (rounded to the cent, within 3 periods, between 5c and 95c). Fills only on trade-through, one contract per side, held to settlement. Makers paid no fees on Polymarket in this period.

| Re-quote | Offset | Markets | Fills | P&L per filled contract | 95% CI | Fills paired | Unpaired P&L per fill |
|---|---|---|---|---|---|---|---|
| Hourly | 1c | 3,113 | 34,000 | -3.19c | -3.69 to -2.67 | 26% | -4.67c |
| Hourly | 2c | 3,072 | 22,980 | -4.26c | -4.86 to -3.70 | 26% | -6.46c |
| Hourly | 3c | 3,029 | 17,773 | -5.01c | -5.59 to -4.44 | 27% | -7.97c |
| Hourly | 5c | 2,920 | 12,774 | -5.72c | -6.38 to -5.09 | 27% | -9.68c |
| 5 minutes | 1c | 3,285 | 78,332 | -2.62c | -3.09 to -2.19 | 15% | |
| 5 minutes, outside sports | 1c | 658 | | -1.13c | -1.59 to -0.65 | | |
| 5 minutes, outside sports | 3c | 611 | | -1.53c | -2.15 to -0.93 | | |

Paired sets earn the full 2d, but only about a quarter of fills pair, and one-sided fills lose more than the spread earns. Sports (live games) is the worst at -5.2c to -9.1c. Real makers earned money on the same venue (H3), so their edge comes from a better fair value and faster updates, not from quoting a spread around recent prices.

## H10: temperature markets against public forecasts

Daily-high markets in 14 cities (New York, Atlanta, Toronto, Dallas, Buenos Aires, London, Seoul, Seattle, Miami, Wellington, Chicago, Ankara, Paris, São Paulo), each at its settlement airport per [PollyWetter's station table](https://pollywetter.com/stations) (for example LaGuardia for New York, Love Field for Dallas, London City for London). Forecast: Open-Meteo's [previous-runs API](https://open-meteo.com/en/docs/previous-runs-api), `temperature_2m_previous_day1` (the run made a day earlier), daily max over the local day. The error model is Normal, with bias per city and sigma per unit fitted on January (288 city-days: sigma 1.5°C, 3.1°F). Tested on February against the market VWAP in the 3 hours before local midnight.

- 362 February city-days, 2,770 bucket markets. Market prices per city-day sum to 1.01 at the median.
- Brier score: model 0.099, market 0.076. Model minus market +2.29 x 10^-2 per bucket (CI +1.88 to +2.70): the market is better.
- Trading the model (buy when model - price beats a threshold, paying 1c half-spread; weather markets were fee-free): over 3c, -1.57c per contract (CI -3.14 to -0.01, 1,543 trades); over 5c, -1.44c; over 10c, -1.42c.
- Caveats: Open-Meteo's grid point is not the station, Polymarket reads whole-degree METAR highs, and the station list is current rather than as of early 2026 (Paris may have used a different airport then). A better model could do better. A plain day-ahead forecast does not.

## H11: Finance longshots by type

Cheap side under 10c in Finance markets. Maker = maker selling the cheap side. Gap = price - payout rate.

| Slice | Markets | Maker P&L | 95% CI | Gap | 95% CI |
|---|---|---|---|---|---|
| All Finance | 5,433 | +1.00c | +0.37 to +1.85 | +0.88c | +0.29 to +1.53 |
| Macro and Fed (CPI, jobs, Fed chair, rates) | 296 | +1.19c | +0.54 to +2.65 | +1.16c | +0.52 to +2.50 |
| Stock and index ranges | 921 | +0.74c | -0.31 to +1.72 | -0.30c | -0.82 to +0.13 |
| Daily Up/Down (stocks, FX, indices) | 862 | +0.35c | -1.19 to +1.47 | -0.08c | -1.38 to +0.90 |
| Above/below a strike | 2,061 | -4.61c | -13.05 to +1.03 | -3.17c | -6.87 to -0.79 |
| Index underlyings | 920 | +0.39c | -1.08 to +1.49 | -0.11c | -1.41 to +0.82 |
| FX underlyings | 27 | +0.38c | too few | -2.88c | -7.01 to -0.03 |
| January | 2,760 | +0.82c | +0.08 to +1.78 | +0.72c | -0.12 to +1.64 |
| February | 3,008 | +1.68c | +0.91 to +3.21 | +1.40c | +0.65 to +2.65 |
| 2-5c band | 3,258 | +2.81c | +0.85 to +3.35 | +2.36c | +0.02 to +3.03 |

The Finance effect holds in both months but sits in macro and Fed questions, not in the index and currency ranges that H11 names. On Kalshi, test economics and Fed series first (KXFED, CPI, payrolls), remembering that CPI, payrolls and U3 charge maker fees.

## What changes on Kalshi

1. H1: keep the recorder running for the 500-window test, but expect a negative result; the last-10-seconds idea has no Polymarket support.
2. H3, H9: any Kalshi maker test needs the trade-through fill rule and a fair value better than recent VWAP. Trade-based maker P&L overstates what a resting order earns.
3. H6: a cross-venue BTC trade needs both venues settling on the same number. Different indices and starting prices make the basket a bet on the gap between them.
4. H11: retarget to Kalshi economics and Fed series.
5. H4, H5: use order-book snapshots (the scanner), not trades.
