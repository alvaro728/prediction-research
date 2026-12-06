# Project status and handoff

Last updated 6 December 2026. Read this first when picking the work up in a new session.

## Where everything lives

| Thing | Location |
|---|---|
| Research plan | Alvaro's plan of 3 Dec 2026; Hugo's seven-item checklist is the backbone |
| Code and data | This repo (private), branch `main`. Hugo (@hboogiee) invited with write access |
| Hypotheses and kill rules | `research/hypotheses.csv` (H1 to H19 written; audit of H1 to H11 in `research/hypothesis_audit.md`) |
| Market survey | `research/market_survey.csv` (40 of 40, from the 6 Dec snapshot); market-wide discovery in `research/market_discovery.md` |
| Results | Executed notebooks in `notebooks/`; fee findings in `mechanics/README.md` |
| Dashboard | Source in `dashboard/`, public at https://prediction-research.pplx.app; panel guide in `docs/dashboard-guide.md` |
| Paper notes | `papers/` (11 notes, all seeded) |
| Polymarket work | Plan in `docs/polymarket-plan.md`; code in `polymarket/`; results in `research/polymarket_h2_h3.md` and `research/polymarket_all_hypotheses.md` (every H) |
| Automation | `tests.yml` (pytest), `daily-scan.yml` (H4/H5 scanner, 14:30 UTC), `daily-h18.yml` (H18, 14:30 UTC) |

## Ground rules

Paper trading until a hypothesis passes its kill rule. Quarter Kelly and a cap on the first pilot after that. Read-only API keys only. Hugo owns workspace, data access and tooling; Alvaro owns mechanics, stats and backtests.

## Results so far (smoke-test samples, nothing final)

- H1: 472 BTC windows, final-minute 90 cent+ taker −0.59 cents (CI −1.74 to +0.35). Last 10 seconds +0.71 cents but only 37 windows. Recorder: 13 of 500 windows.
- H2: longshot gap 1.97 cents vs 2.22 cents cost, inside costs.
- H3: maker on NO vs YES longshots +2.05 cents (CI 0.82 to 2.98). The only promising idea so far.
- Polymarket cross-check (Jan-Feb 2026, 51M longshot fills): H2 gap +0.06c (about zero); H3 maker +0.22c (CI -0.16 to +0.53), +0.66c in the 2-5c band, about a third of Kalshi, spread over 141k maker wallets. Makers also earn buying longshots, so it looks like spread capture. Finance longshots are the exception (maker +1.00c), now H11.
- H4/H5: 166,345 markets scanned, 2 riskless flags worth $0, 130 conditional flags that are not true arbitrage.
- Polymarket pass over every H (Jan-Feb 2026, `research/polymarket_all_hypotheses.md`): every test came out kill-consistent except H11. H1 final-minute favourites -1.19c on 17,390 windows (last 10 s -0.77c). H3 resting-quote proxy -0.2c to -2.0c. H6: Kalshi and Polymarket BTC 15-min settled differently in 10.6% of 198 windows, which eats the apparent cross-venue gap. H8 yield below cash. H9 two-sided quoting -1.1c to -5.7c. H10 day-ahead forecasts lose to the market (Brier 0.099 vs 0.076). H11: Finance edge sits in macro and Fed markets (+1.19c). H7 not testable there.
- R1 audit (6 Dec, `research/hypothesis_audit.md`): H1's Polymarket kill transfers weakly (Kalshi settles on a 60-second average); H4/H5 need 48 hours of `watch` at 60 s before a kill; H6 re-scoped to same-fact events; H8 reopened on Kalshi (positions earn the 3.50% APY, so the benchmark is zero); H10 day-ahead dead, same-day moves to H13; H11 is a post-hoc pick whose interval resamples markets, not events. Kalshi H2/H3 intervals hold when resampled by event or series (`research/recluster_h2_h3.py`). New H12 to H19.
- R2 discovery (6 Dec, `research/market_discovery.md`): sports is 93% of dollars traded; Economics and Financials have the widest spreads; H13 (partly observed outcomes) and H12 (mention NO maker) recommended for R3.

## Open items

1. Hugo: Kalshi read-only API key (unlocks WebSocket order book and CF Benchmarks for the recorder). Gates H1 and H3, two of the five Gate 2 calls.
2. R3: agree the two experiments (recommended H13 and H12). Write the H12 and H11 pre-registrations before running either.
3. H11: re-run the Polymarket interval resampled by event; then the Kalshi economics and Fed test.
4. H3 resting-order fill simulation on Kalshi once order book data is recorded; use the trade-through rule from `polymarket/full.py`.
5. H4/H5: 48 hours of scanner `watch` at 60-second intervals.
6. H18: the daily logger is `h18/` (`.github/workflows/daily-h18.yml`, 14:30 UTC). Kalshi KXFEDDECISION books record with no key. CME FedWatch has no unauthenticated feed (the EOD API returned 401 on 6 Dec and is a paid OAuth product). The job records that gap until `CME_FEDWATCH_CLIENT_ID` and `CME_FEDWATCH_CLIENT_SECRET` are set as Actions secrets.
7. Agree weekly call, account, budget and test order before Gate 1 (20 December).

## Updating the dashboard

```bash
python3 dashboard/export_data.py
cd dashboard && npm ci && npm run build   # output in dashboard/dist/public
```

The public site only changes when it is redeployed and republished; Alvaro approves each republish.
