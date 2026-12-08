# H11 event-clustered rerun plan (Polymarket Finance, already-seen sample)

Written Sunday 6 December 2026, about 5:30 PM ET. Research only. This is a plan: it was not run, and it does not compute a new interval.

**Complements, and does not replace, the H11 pre-registration.** The confirmatory Kalshi test, series list, band, fees, months, kill rule and statistical spec live in `research/preregistrations/H11.md` on PR #4 (https://github.com/alvaro728/prediction-research/pull/4, head `da0ca67`, 5:20 PM ET 6 Dec). This file only specifies the Polymarket-by-event robustness check that the audit asked for, and then how the Kalshi test follows once that pre-reg is locked. Where the two could disagree, the pre-reg wins.

PR #4 section 12, question 9, already says this re-run is not a substitute for the Kalshi test and that lock does not wait for it. That default is left unchanged.

## 0. Why this is a robustness check, not confirmation

H11 is post-hoc. It was added on 4 December 2026 from the Polymarket Finance longshot result, then sliced into macro/Fed after that Finance result had been seen (`research/polymarket_h2_h3.md`; `research/polymarket_all_hypotheses.md` section H11; `research/hypothesis_audit.md`). The published macro/Fed interval, +0.54c to +2.65c, resamples markets, not events. One CPI release or one Fed-chair question lists many outcomes that settle together, so a market-clustered interval is probably too narrow.

Re-running the same January–February 2026 Polymarket slice, even with a better cluster, re-uses already-seen data. PR #4 section 10 is explicit: those months, those slices and that market-clustered interval cannot be used again to keep or kill H11. A wider or still-positive event-clustered interval here can only change how much weight that Polymarket lead is given. Confirmation is only post-lock Kalshi settlements on the frozen series.

## 1. Where the data and code live

### Already in the repo (do not rebuild these to get the published numbers)

| Path | What it is |
|---|---|
| `research/polymarket_all_hypotheses.md`, section H11 | Headline table. Macro and Fed: 296 markets, maker +1.19c, 95% CI +0.54 to +2.65; gap +1.16c, CI +0.52 to +2.50. Written from the all-hypothesis pass. |
| `research/polymarket_h2_h3.md` | Origin of H11 (4 Dec). All Finance maker +1.00c, CI +0.38 to +1.89; gap +0.88c, CI +0.31 to +1.61. Phase 1, `polymarket/analyze.py`. The Finance CI differs slightly from the all-hypothesis pass (there, All Finance is +0.37 to +1.85). Use the all-hypothesis file as the target to reproduce. |
| `research/hypothesis_audit.md` | Post-hoc label; the request to re-run by event; Kalshi Research Economics calibration as a prior against. |
| `data/polymarket/derived/full/h11.json` | Committed machine output of `polymarket/full.py` `h11()`. Keys: `all`, `by_kind` (includes `macro/Fed`), `by_under`, `by_month`, `by_price_band`. Cluster in this file is `market_id`. |
| `data/polymarket/derived/h2_h3_2026-01-01_2026-02-28.json` | Phase 1 H2/H3 totals, including the Finance row, clustered by market. |

### Code to reuse, not rewrite

| Path | Role |
|---|---|
| `polymarket/full.py` | `finance_types()`, `h11()`, `summarise()`, `markets()`. This is the function that produced `h11.json`. |
| `polymarket/analyze.py` | `scan()`, `boot()` (percentile bootstrap, `N_BOOT = 2000`, `SEED = 7`, resamples the rows it is given). `h11()` already calls `summarise()`, which first collapses to one row per `cluster`. Today `h11()` sets `cluster = market_id`. |
| `polymarket/build.py` | Rebuilds `data/polymarket/longshots/YYYY-MM-DD.parquet` from the Hugging Face trades, then deletes the raw day file. Git-ignored, as designed. |
| `polymarket/hf.py` | Downloads `markets.parquet` (and trades partitions) from [vgregoire/polymarket-users](https://huggingface.co/datasets/vgregoire/polymarket-users). Cite [Akey, Grégoire, Harvie and Martineau](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=6443103), CC-BY 4.0. |
| `research/recluster_h2_h3.py` | The Kalshi analogue: same seed 7, 2,000 resamples, clusters of `ticker` / `event_ticker` / `series_ticker` on the smoke sample in `data/h2/`. Use it as a pattern, not as the H11 script. |
| `research/preregistrations/H11.md` section 8 and `power.py` `h11` | The confirmatory statistical spec and the power model. The re-run should match section 8 on the interval definition so the two write-ups are comparable. |

### Inputs that have to be rebuilt locally

Raw trades and `markets.parquet` are not in git (`data/polymarket/*` is ignored except `derived/`). Rebuild the same window:

```bash
python -m polymarket.build --start 2026-01-01 --end 2026-02-28
```

That is the command already documented in `research/polymarket_h2_h3.md`. It needs the Hugging Face dataset. Do not extend the date range, and do not include markets still unresolved at the dataset end (29 March 2026): `scan()` already drops those, and changing that would not be the same sample.

`markets.parquet` includes `event_id`. `yes_markets()` in `polymarket/full.py` already reads `market_id` and `event_id` from it. `finance_types()` and `h11()` currently do not join `event_id`; that is the only structural change this plan needs.

## 2. Sample and slice (frozen, already seen)

Do not recut the slice. Use the same definitions that produced the published table.

- **Window.** Fills from 1 January through 28 February 2026, after the filters already in `scan()`: side priced under 10c, self-trades dropped, unresolved markets dropped.
- **Category.** Dataset label `category == "Finance"` (classifier labels, not Kalshi's, as the Phase 1 write-up already warns).
- **Kind, frozen regex** from `finance_types()` in `polymarket/full.py`, first match wins, in this order: `up/down`; `range` (`close at $`, `close at <`, `close at >`, `between $`); `touch` (`reach $`, `hit $`, `(LOW)`, `(HIGH)`, ` reach `, ` dip `); `above/below strike` (`above`, `over $`, `below`, `settle over`, `settle under`); `earnings`; then **`macro/Fed`**:

  `(?i)unemployment|CPI|inflation|Fed |Federal Reserve|interest rate|GDP|payroll|jobs`

- **Headline slice.** `kind == "macro/Fed"` and `taker_bought_cheap` (maker sold the cheap side). This is the 296-market row. Do not promote the 2–5c band, or any other cut, to the headline (PR #4 section 11).
- **Metric on this sample.** Trade-based maker P&L per contract, `c - won`, makers pay no Polymarket fee, rebates ignored. This is *not* the Kalshi primary metric (maker fee and half spread, trade-through fills). Keep the two numbers labelled as different objects.
- **Weight.** Contract-weighted (`quantity`), as in `summarise()`.

Secondary rows, all labelled exploratory and already published at market cluster: All Finance; by month; by `under` (index, FX, single stock, commodity, other); 2–5c band. Re-report them with event clusters so the table is complete. They do not decide the robustness screen in section 5.

## 3. Event-grouping definition

**Primary cluster: the dataset's `event_id`.** Join `markets.parquet` to the per-market H11 table on `market_id`. One Polymarket event is one cluster, however many markets (strikes, buckets, wordings) it lists. This is the analogue of Kalshi `event_ticker` in PR #4 section 2: "One CPI print or one Fed meeting is one event, however many strikes it lists."

Rules:

1. Do not invent an event key from the question text, the `kind` regex, or the calendar date. Those are not the native event.
2. Do not silently fall back to `market_id` when `event_id` is missing. That would recreate the interval the audit already called too narrow.
3. Before computing the headline interval, tabulate: number of markets, number of distinct `event_id`, markets per event (min, median, max), and the count of markets with a null or blank `event_id`.
4. If any market in the headline slice is missing `event_id`, the headline event-clustered interval is not reported as such. Stop, write the missingness table, and only proceed if a written amendment says how those rows are handled. A later amendment is logged; it is not invented here.
5. Report the event count `G` next to every interval. Under 30 events, show the interval and mark it "under 30 clusters", the same rule as `summarise(min_clusters=30)` and PR #4 section 8.

**Exploratory sensitivity, not the headline.** Cluster also by the pair (`kind`, UTC date of `expiration_time`), in case related questions were split across `event_id`s. Label it exploratory. If it is the one that changes a sign or whether zero is inside the interval, say so; do not substitute it for `event_id`.

## 4. Interval and standard-error spec

Match PR #4 section 8, with the bootstrap also reported at the repo's historical 2,000 resamples so the published market-clustered interval can be compared fairly.

Let event `e` have contract-weighted sums `S_e = sum_i v_{ei}` and `W_e = sum_i w_{ei}`, where `v` is maker P&L (or gap, for the companion row) in dollars per contract and `w` is contracts. The point estimate is the contract-weighted mean

`theta = (sum_e S_e) / (sum_e W_e)`

reported in cents as `100 * theta`.

**Cluster bootstrap (decision statistic for the robustness screen).** Event-cluster percentile bootstrap: resample the `G` events with replacement, recompute `theta*`, take the 2.5th and 97.5th percentiles. Seed 7, same as `analyze.boot` and `recluster_h2_h3.py`.

- Headline interval: **10,000** resamples, as in PR #4 section 8.
- Comparison interval: **2,000** resamples, as in `polymarket/full.py`, so a change in width is not an artefact of a longer bootstrap.
- Implementation: collapse to one row per event first, then pass those rows to the existing `boot()` (or the same algorithm). `summarise()` already does this once `cluster` is `event_id`. For 10,000 resamples, call it with `N_BOOT = 10000` or an explicit argument; do not change `SEED`.
- "Includes zero" means the interval contains 0, as in PR #4 section 8.

**Cluster-robust standard error (reported beside the interval, not a substitute for it).** CR1 factor `G / (G - 1)`, same as PR #4 section 8. For this weighted mean,

`u_e = S_e - theta * W_e`

`se(theta) = sqrt{ [G/(G-1)] * (sum_e u_e^2) / (sum_e W_e)^2 }`

Report `100 * se(theta)` in cents. If `G < 2`, there is no SE and no interval.

**Reproduction gate, before any event-clustered number is quoted.** Re-run the current `h11()` unchanged (cluster = `market_id`, 2,000 resamples, seed 7) and confirm the macro/Fed maker interval matches the published +0.54c to +2.65c (and 296 markets) to the cents already printed. If it does not, stop and fix the rebuild; do not publish a new event-clustered figure until the old one is reproduced.

**What not to do.** Do not cluster by market and call that the headline. Do not quote only the narrower of the market and event intervals. Do not treat a trade-through or half-spread adjustment on this Polymarket sample as the H11 confirmatory metric (that is the Kalshi test).

## 5. What result would downgrade or drop H11 before any Kalshi test

This screen applies only to the Polymarket prior. It cannot keep or kill the pre-registered Kalshi test (PR #4 sections 9–11). "Drop" here means drop the Polymarket lead as a reason to spend time on H11, not a registered kill.

Apply the screen to the headline slice only (macro/Fed, maker sells the cheap side, `event_id` clusters, 10,000-resample interval).

| Event-clustered result | Action |
|---|---|
| Point estimate at least 1c, and the 95% interval is entirely above zero | The Polymarket lead is **robustness-supported**, still post-hoc, still not confirmation. The Kalshi test proceeds as pre-registered, with the Economics prior unchanged. |
| The interval includes zero, or the point estimate is under 1c but still positive | **Downgrade.** Stop citing +0.54c to +2.65c as evidence of an edge. The market-clustered interval was too narrow, or the point estimate does not clear the register's 1c bar even on already-seen data. H11 stays on the register and the pre-reg can still lock; running the Kalshi collector for H11 is no longer justified by this slice. Priority stays 3. |
| Point estimate is 0 or less, or the interval lies entirely at or below zero | **Drop as a lead.** Park H11 for month one. Do not start a Kalshi H11 collector before Gate 2. Leave the pre-reg in place so a later confirmatory test can still be run if someone chooses to; this sample is not that test. |
| Reproduction gate fails; `event_id` is missing; or `G < 2` | **Inconclusive robustness check.** Do not quote the old interval as reliable. Write the missingness or reproduction failure. Do not invent a fallback cluster. |

A leave-one-event-out check is exploratory: if removing a single event takes the point estimate to 0 or less, say so in the write-up. It does not add a new kill clause to the pre-reg.

Write the result into a short note, for example `research/h11_event_clustered_rerun_results.md`, citing this plan and PR #4 section 10. Do not edit `kill_if` in `hypotheses.csv` from this re-run.

## 6. How the Kalshi Economics and Fed test follows

After the robustness check, the confirmatory test is exactly the pre-reg on PR #4. The items below are copied for operators so this plan can be read on its own; if a number here ever drifts from `research/preregistrations/H11.md`, the pre-reg is the source.

**Series, frozen, all `category: Economics` on the series object read 6 December 2026.** No series is added after a result is seen.

| Series | `fee_type` | `fee_multiplier` | Maker fee |
|---|---|---|---|
| `KXFED` | `quadratic_with_maker_fees` | 1 | schedule formula |
| `KXFEDDECISION` | `quadratic_with_maker_fees` | 1 | schedule formula |
| `KXRATECUTCOUNT` | `quadratic_with_maker_fees` | 1 | schedule formula |
| `KXCPI` | `quadratic_with_maker_fees` | 1 | schedule formula |
| `KXCPIYOY` | `quadratic_with_maker_fees` | 1 | schedule formula |
| `KXPAYROLLS` | `quadratic_with_maker_fees` | 1 | schedule formula |
| `KXU3` | `quadratic_with_maker_fees` | 1 | schedule formula |
| `KXGDP` | `quadratic_with_maker_fees` | 1 | schedule formula |
| `KXFEDFUNDSYEAR` | `quadratic` | 1 | 0 |
| `KXJOBLESSCLAIMS` | `quadratic` | 1 | 0 |

Index and currency tickers are not in this list (PR #4 Q1 default). `KXJOBLESSCLAIMS` stays even though it is also on the H13 list (Q7 default). An H13 episode is not an H11 fill.

**Band.** YES mid in `[0.01, 0.10)`. Mid is `(yes_bid + yes_ask) / 2` from a real book at entry. The 2–5c Polymarket row is not a registered band.

**Months.** December 2026 after the lock timestamp, through March 2027. 2025 and pre-lock 2026 settlements are not confirmatory, even if unseen (Q2).

**Cluster.** Kalshi `event_ticker`. Decision statistic: 95% event-clustered percentile bootstrap, 10,000 resamples, seed 7, plus the CR1 cluster-robust SE, as in section 8 of the pre-reg.

**Primary metric and fills.** Mean net P&L per filled contract, after maker fee and half spread, one contract, trade-through fills. Entry default: 24 hours before the market's `close_time`; cancel 15 minutes before `close_time` (Q3). Maker fee from the 7 July 2026 schedule already in `mechanics/README.md`; `quadratic` series have maker multiplier 0. At one contract, cent rounding can itself be 1c (Q5).

**Kill rule**, register text unchanged:

> Maker P&L on the NO side of Financials longshots is under 1c after maker fees, or its interval includes zero

Operational reading is in PR #4 section 9: either clause kills; both must hold to survive (point estimate at least 1c, interval entirely above zero). Applied once, on settlements from lock through 31 March 2027. The 3 January 2027 Gate 2 note is a progress report, not the verdict. No fills is INCONCLUSIVE, not a kill.

**Prior against.** Kagan and Baiocchi, "Calibration in Prediction Markets: Theory and Evidence" (August 2026, revised October 2026), https://kalshi.com/research/kalshi-research-calibration.pdf: calibration is stronger for high-attention categories listed well in advance, such as Economics. Section 4.3.2: Economics Brier scores decline from 0.108 at three months to 0.068 at close. The pre-reg already cites this and notes that the paper does not use the audit's exact words "best-calibrated". A pass should still be read as surprising. Power: a 1c MDE needs on the order of 1,800 filled events; four months of these releases will not get there (`power.py` `h11`).

**Order of work.** (1) Lock PR #4, including this pre-reg, target Friday 11 December 2026. This re-run does not block that lock. (2) Analyst runs this plan when convenient, before anyone again cites +0.54c to +2.65c as a reason to prioritise H11. (3) Apply section 5. (4) Only then, if the lead is not parked, collect the post-lock Kalshi sample. Do not start that collector from this file (PR #4 section 4 already says the same).

## 7. Suggested implementation sketch (not executed)

A small addition next to `h11()` is enough: join `event_id` from `markets()`, keep `market_id` as a comparison cluster, write a new JSON (for example `data/polymarket/derived/full/h11_event.json`) and a short results note. Do not overwrite `h11.json`. Do not merge that change in the same PR as a results file if the results are not yet generated.

Tests, if added, should check: the regex and first-match order in `finance_types()` are unchanged; `event_id` is the cluster for the headline; missing `event_id` blocks the headline interval; seed 7 and the two bootstrap lengths are explicit; the reproduction gate compares to the committed `h11.json`.

## 8. What this plan does not do

- It does not run the re-run or print a new interval.
- It does not change `research/preregistrations/H11.md`, `hypotheses.csv` `kill_if`, or `research/data_sources.md`. PR #12 already says the repo is public in the status and dashboard docs.
- It does not add index or FX Kalshi tickers.
- It does not read any Kalshi price, trade, book or `result` for these series.
