# Project status and handoff

Last updated 4 December 2026. Read this first when picking the work up in a new session.

## Where everything lives

| Thing | Location |
|---|---|
| Research plan | Alvaro's plan of 3 Dec 2026; Hugo's seven-item checklist is the backbone |
| Code and data | This repo (private), branch `main`. Hugo (@hboogiee) invited with write access |
| Hypotheses and kill rules | `research/hypotheses.csv` (H1 to H10 written, H11 to H15 open) |
| Market survey | `research/market_survey.csv` (0 of 40 done) |
| Results | Executed notebooks in `notebooks/`; fee findings in `mechanics/README.md` |
| Dashboard | Source in `dashboard/`, public at https://prediction-research.pplx.app; panel guide in `docs/dashboard-guide.md` |
| Paper notes | `papers/` (11 notes, all seeded) |
| Next data work | `docs/polymarket-plan.md` |
| Automation | `tests.yml` (pytest) and `daily-scan.yml` (H4/H5 scanner, 14:30 UTC) |

## Ground rules

Paper trading until a hypothesis passes its kill rule. Quarter Kelly and a cap on the first pilot after that. Read-only API keys only. Hugo owns workspace, data access and tooling; Alvaro owns mechanics, stats and backtests.

## Results so far (smoke-test samples, nothing final)

- H1: 472 BTC windows, final-minute 90 cent+ taker −0.59 cents (CI −1.74 to +0.35). Last 10 seconds +0.71 cents but only 37 windows. Recorder: 13 of 500 windows.
- H2: longshot gap 1.97 cents vs 2.22 cents cost, inside costs.
- H3: maker on NO vs YES longshots +2.05 cents (CI 0.82 to 2.98). The only promising idea so far.
- H4/H5: 166,345 markets scanned, 2 riskless flags worth $0, 130 conditional flags that are not true arbitrage.

## Open items

1. Hugo: Kalshi read-only API key (unlocks WebSocket order book and CF Benchmarks for the recorder).
2. Polymarket Phase 1 per `docs/polymarket-plan.md`: loader, selective pulls, H3 with trader identity, H2 and H1 on Polymarket.
3. H3 resting-order fill simulation once order book data is recorded.
4. Agree weekly call, account, budget and test order before the first review gate.
5. Fill the market survey.

## Updating the dashboard

```bash
python3 dashboard/export_data.py
cd dashboard && npm ci && npm run build   # output in dashboard/dist/public
```

The public site only changes when it is redeployed and republished; Alvaro approves each republish.
