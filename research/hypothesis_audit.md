# R1: Audit of the hypothesis register (H1 to H11)

Written 6 December 2026, after the Polymarket pass (`research/polymarket_all_hypotheses.md`). Job: challenge each finding, say what would change the verdict, and list the new hypotheses (H12 to H19) now in `research/hypotheses.csv`.

Ground rule unchanged: Polymarket results are evidence about mechanics. Only a Kalshi test can keep or kill H1 to H5 at Gate 2 (3 January 2027).

## Verdicts after the audit

| H | Before audit | After audit | Why it changed or held |
|---|---|---|---|
| H1 final minute, 15-min crypto | Likely dead | **Open; the Polymarket kill transfers weakly** | Kalshi settles on the 60-second average of BRTI before close (`mechanics/README.md` section 4). Polymarket settles on one Chainlink print. With an average, every second that passes locks 1/60 of the result, so the final-minute favourite is more predictable on Kalshi than on Polymarket. The idea H1 rests on does not exist on Polymarket. Keep the recorder; the 500-window Kalshi test is the only valid one |
| H2 longshot bias, taker | Likely dead | Dead as a taker trade, as before | Kalshi gap 1.97c sits inside 2.22c of costs; Polymarket shows no general bias. One weakness: the Kalshi smoke sample is 7 days with trades capped near expiry. [Kalshi Research's calibration paper](https://kalshi.com/research/kalshi-research-calibration.pdf) reports that apparent miscalibration flips sign once time-to-resolution is measured from when the event happened, not from the administrative close. The full 2025-26 pull should bucket by event time, not `close_time` |
| H3 resting NO on longshots | Lead, fragile | **Fragile, and the Kalshi number is probably overstated** | The +2.05c is trade-based maker P&L. On Polymarket the same split gave +0.22c, and a trade-through fill rule turned it into -0.2c to -2.0c. Expect the Kalshi number to shrink the same way. It cannot be decided without the Kalshi fill simulation, which needs recorded books (blocked on Hugo's key). If the key is not in by about 13 December, H3 will reach Gate 2 undecided |
| H4 sum-to-one | Likely dead | Likely dead, but the Kalshi evidence is thinner than it looks | `daily-scan.yml` takes one snapshot a day. The kill rule counts violations a week that last 10+ seconds, and one daily snapshot cannot show something is rare at a 10-second scale. Before calling the kill, run `scanner.scan watch --every 60` for 48 hours |
| H5 nested ladders | Likely dead | Likely dead; same scanner caveat | As H4. Cross-date checks are still not built |
| H6 cross-venue | Dead for crypto | **Dead for crypto only; untested where rules match** | The only test used BTC 15-min markets, which settle on different indices (BRTI vs Chainlink). The written hypothesis still stands for events that settle on the same public fact on both venues (Fed decisions, CPI prints, game winners). Re-scope: hand-match 30 such events |
| H7 pre-release nowcasts | Open | Open, folded into H14 and H18 for gas and the Fed | Not testable on Polymarket. On Kalshi, CPI, payrolls and U3 charge maker fees |
| H8 95-99c yield | Likely dead | **Reopen on Kalshi with the right benchmark** | The Polymarket kill compared the 30+ day yield (+1.5% a year) with cash. Kalshi pays a variable 3.50% APY on cash and on open positions ([Kalshi help center](https://help.kalshi.com/en/articles/13823847-apy-on-kalshi)), so a position earns the same interest that cash would. On Kalshi the benchmark is zero excess return, not cash. The under-7-day buckets still lose (the loss rate beats break-even), so the test is long-dated contracts only. Expect a small, capacity-limited result |
| H9 two-sided quoting | Dead for naive fair value | Dead as written | The kill applies to a VWAP fair value. Any revival needs a better fair value (sportsbook consensus, data feed), which is what H14 and H16 test |
| H10 weather vs forecasts | Likely dead | **Day-ahead dead; same-day not tested** | The test used an Open-Meteo grid point, not the station, and a day-ahead forecast. Kalshi temperature markets settle on the NWS station climate report (for example CLINYC for New York, from the live rules). A day-ahead model losing to the market says nothing about late-day trading, when the station has already logged most of the day's high. That is H13 |
| H11 macro and Fed longshots | Strongest lead | **Lead, but the interval is probably too narrow** | Found by slicing Finance into 10 sub-groups after seeing the Finance result, so it is a post-hoc pick. The 296 macro/Fed markets sit in far fewer events (one CPI release or one Fed-chair question lists many outcomes that settle together), yet the Polymarket bootstrap resamples markets, not events (`polymarket/analyze.py`). Re-run the interval by event before relying on +0.54 to +2.65. [Kalshi Research](https://kalshi.com/research/kalshi-research-calibration.pdf) reports Economics as one of its best-calibrated categories, which is a prior against H11 on Kalshi. Pre-register the exact Kalshi test (series list, price band, maker fee per series, months) before running it |

## Robustness re-run: clustering by event

Every interval in the repo resamples markets. Markets in one event share an outcome, so that can understate the width. Re-run on the committed Kalshi smoke sample (`data/h2/`, script `research/recluster_h2_h3.py`):

| Test | Estimate | By market | By event | By series |
|---|---|---|---|---|
| H3 maker on NO vs YES longshots | +2.05c | +0.82 to +2.98 (624) | +0.84 to +3.05 (575) | +0.88 to +3.03 (526) |
| H2 gap under 10c | 1.97c | +0.77 to +2.82 (825) | +0.68 to +2.82 (753) | +0.74 to +2.81 (678) |

Cluster counts in brackets. The Kalshi intervals hold because the pull takes at most 3 markets per series. The full 2025-26 pull will not have that cap, so cluster it by event from the start. Top 5 series hold 40% of the H3 maker dollars, spread across tennis, college football, college basketball and two politics questions, so no single series drives it.

## Changes to the register

1. **H1:** status note added; the Polymarket result is weak evidence because settlement differs.
2. **H4/H5:** status note added; run 48 hours of `watch` at 60 seconds before the kill call.
3. **H6:** re-scoped to events with matching settlement.
4. **H8:** reopened for Kalshi; benchmark is zero excess return because positions earn APY.
5. **H10:** day-ahead kill kept; same-day moved to H13.
6. **H11:** post-hoc and event-clustering note added; pre-register before the Kalshi run.
7. **New rows H12 to H19** (below). H12 to H15 used the open slots; H16 to H19 are added. H19 came out of the R2 market discovery (`research/market_discovery.md`).

## New hypotheses

| ID | Idea | Evidence for | Evidence against | Kill rule (short) | Cost to test |
|---|---|---|---|---|---|
| H12 | NO-side maker in Kalshi mention markets | WSJ analysis of 35,000+ mention markets: YES at 50c paid about 40% of the time ([summary](https://www.desilvalawoffices.com/articles/blog/2026/may/the-wsj-found-that-0-1-of-prediction-market-acco/)); low YES overpriced in every category ([Barbosa](https://lfpmb.com/articles/cross-category-calibration-analysis)); NO-side maker the clearest outlier ([DanMcInerney/kalshi-analysis](https://github.com/DanMcInerney/kalshi-analysis/blob/main/README.md)); Kalshi Research finds Mentions less calibrated | An earnings-mention backtest of +4.1c went to -3.6c out of sample ([palashpawar](https://github.com/palashpawar/kalshi-earnings-edge)); another test found the edge was the spread ([benw13](https://github.com/benw13/prediction-market-research/blob/main/HYPOTHESES_MENTION_MAKER_FWD.md)); old mention data is archived | NO maker P&L under 0 after fees on a frozen holdout with trade-through fills, or 75%+ of P&L in one price bucket | Low: public trades and `/historical` |
| H13 | Partly observed outcomes: markets where part of the settled number is public before close (TSA weekly average, weather highs after the afternoon peak, YouTube daily views, monthly snowfall) | Structural: TSA posts daily screenings, NWS posts hourly station observations, both before close | Bots likely watch the obvious ones; depth may be tiny near the decided side | Fewer than 5 a week where price differs from the data-implied probability by more than fee plus half spread, at $50+ depth, lasting 60+ seconds | Low: free public feeds plus the scanner |
| H14 | AAA gas markets lag wholesale gasoline | Retail gas follows wholesale with a lag ("rockets and feathers"); AAA gas markets are among the most traded non-sports series (table in `research/market_discovery.md`) | Lag is well known; daily markets near the strike may already price it | Model on lagged RBOB plus recent AAA prints shows no Brier gain over the market across 30+ settled weekly or monthly markets after fees and half spread | Low: EIA spot and retail series are free |
| H15 | Cross-game parlays (combos) are overpriced against the product of their legs | [Moshrefi, arXiv 2607.14430](https://arxiv.org/abs/2607.14430), 23M Kalshi moneyline trades: overpricing grows with leg count | Selling combos means answering RFQs, which may need market-maker status; combo takers pay a 2x fee multiplier | Markup under 1c per combo after fees, or we cannot be the seller | Feasibility check first |
| H16 | In-game sports prices under-react to public play-by-play | [Angelini and De Angelis, arXiv 2606.07811](https://arxiv.org/abs/2606.07811): NBA prices move about 0.64 for each 1.00 change in a benchmark win probability, and the gap predicts drift over the next minutes, more in thin markets | Needs a live feed and a win-probability model; big sports series charge maker fees | Drift after reaction latency does not beat taker fee plus half spread across 200+ events | High: engineering |
| H17 | Sports favourites are underpriced in the last 10 minutes before settlement | Same paper as H15: calibration turns step-like near expiry | Polymarket H1 found the final minute is the worst time to buy favourites in crypto | Buying the 85-99c side in the last 10 minutes nets 0 or less after taker fee across 300+ games | Low: public Kalshi trades |
| H18 | Kalshi Fed decision markets deviate from fed funds futures | KXFEDDECISION holds about $6.8M of open interest (snapshot 6 Dec); the December decision market closes 9 December | Professional traders arbitrage both; maker fees apply | Gap within combined fees and half spread on 90%+ of daily checks over 2 FOMC cycles | Low: record CME FedWatch daily, starting before the 9 December decision |
| H19 | Weekly strait-traffic markets misprice the count that public ship-tracking already shows | Settles on IMF PortWatch transit calls, built from AIS and published Tuesdays 9 AM ET, an hour before close ([PortWatch](https://portwatch.imf.org/pages/data-and-methodology)) | PortWatch revises counts; free AIS coverage may be patchy; spoofing near Hormuz | Free AIS count misses PortWatch's weekly total by more than the strike spacing in 3 of 8 weeks | Medium: AIS feed |

## What to do before Gate 1 (20 December)

- Pre-register H11 and H12 in writing (series, bands, fees, holdout months) before running either.
- Run 48 hours of scanner `watch` at 60-second intervals for H4/H5.
- Start recording CME FedWatch and Kalshi KXFEDDECISION daily for H18 before the 9 December decision.
- Chase Hugo's read-only key: it gates H1 and H3, two of the five Gate 2 calls.
