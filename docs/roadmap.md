# Approved research and engineering roadmap

Build a two-person research operation that discovers, validates, and eventually monetizes sustainable edges across prediction markets. The first system milestone is live paper trading with reproducible historical replay. Kalshi is the first live data venue. Polymarket history is an independent research source. Real order submission and capital deployment require a separate decision and authorization.

## Start both tracks immediately

- **Hugo, engineering and data quality.** Harden and deploy a narrow market-data collector. Start historical pulls before the simulator exists. Use BTC 15-minute markets to exercise frequent settlement cycles, and add research markets only when a study can name the data it needs.
- **Alvaro, alpha discovery.** Start historical screens and a versioned research register immediately. Screen statistical calibration and base rates, structural relationships, information and public releases, order flow and market making, on-chain behavior, cross-venue basis, and cross-asset hedging. Run at most two research sprints at once. Select them by evidence, independent opportunities, conservative net dollars, capacity, capital, and cost to test.
- **Both, weekly review.** Record continue, collect, or stop for each study. Give every addition to the collection watchlist an owner, review date, and data budget. Keep the market-wide daily snapshot as a low-cost survey of new markets, category coverage, liquidity, and rules changes. Reserve a rotating slot for a neglected category. Keep continuous trades and depth on an explicit watchlist.

## Architecture

Use one Python application with the same strategy logic, simulated execution, risk checks, and ledger in historical replay and live paper. Capture original venue payloads and normalized contract, book, trade, and settlement records. Preserve source and arrival times, sequence, provenance, and gaps. Use the recorder's JSONL during E1. Add immutable Parquet archives with manifests and query them with DuckDB. Use SQLite with a single writer for paper orders, cash, positions, and restart state. Run live capture and paper on one small Linux VM after approval, with daily off-host backups. Start with a $25/month infrastructure planning ceiling, excluding data subscriptions. Keep research and reports local and reproducible.

Reuse the Kalshi REST client, signer, book math, recorder sink, pullers, notebooks, fee fixtures, and scanner payoff checks. Improve capture integrity and exact accounting where they are used. Keep trade-price studies as screens. Stop using old watch-mode flags as duration evidence. Keep the dashboard backend outside the runtime. Defer distributed infrastructure, a dashboard rebuild, full-market depth capture, paid feeds without a defined test, automatic contract matching, blockchain nodes, and extra venue or hedge adapters without demonstrated research need.

## Existing evidence and priorities

These are inherited results and screening judgments. They do not select the next strategy. See the [Kalshi handoff](project-status.md), [Polymarket studies](../research/polymarket_all_hypotheses.md), and [hypothesis register](../research/hypotheses.csv).

| Study | Evidence and next disposition |
|---|---|
| H1 · Crypto favorites | Kalshi final-minute taker return was −0.59¢ across 472 BTC windows with an interval crossing zero. The positive last-ten-second slice covered only 37 windows. Polymarket's larger 15-minute sample was negative, including the last ten seconds. Keep as a data and replay benchmark. Frequent windows give no assurance of depth at entry. |
| H2 · Longshot calibration | Kalshi's 1.97¢ gap was inside estimated costs of 2.22¢, based in part on a separate open-market spread snapshot. Polymarket's broad gap was +0.06¢ with an interval crossing zero. Re-test a subcategory only with independent evidence and contemporaneous executable prices. |
| H3 · Resting orders against longshots | Kalshi's +2.05¢ came from existing makers. Polymarket's +0.22¢ interval crossed zero and trade-through proxies lost 0.2–2.0¢. Study queue access, fills, and adverse selection before estimating dollars. |
| H4 · Exclusive baskets | Kalshi found no material edge on the initial snapshot. Polymarket's approximately one YES and two NO qualifying observations per week relied on trade prices and retrospective set membership. Count simultaneous depth only for baskets with reviewed payoff rules. |
| H5 · Nested thresholds | Roughly 0.24 Polymarket observations per week met the $50 threshold using proxy prices. The reported $637 over two months did not model executable depth or failed legs. Keep the payoff screen and classify distinct episodes. |
| H6 · Cross-venue BTC | 21 of 198 matched windows settled differently. Flagged baskets earned +0.12¢ per set with a wide interval. Align exact settlement terms and test synchronized size before treating any difference as arbitrage. |
| H7 · Nowcasts and releases | Untested. There were too few independent macro events and no as-issued forecast archive in the original study. Check archived release times, quote depth, and frequency before commissioning a study. |
| H8 · Near-expiry yield | Returns were near zero overall and generally negative through a week. The 30-plus-day Polymarket slice earned about 1.5% annualized. Compare actual time to cash release, tail risk, and opportunity cost before allocating collateral. |
| H9 · Two-sided quoting | Previous-VWAP quoting was negative across tested offsets. Unpaired fills drove losses. Reopen with a differentiated fair value and evidence of accessible two-sided flow. |
| H10 · Weather forecasting | 362 out-of-sample city-days gave Brier 0.099 versus 0.076 for market prices. The tested strategy lost about 1.4–1.6¢. Reopen with a specific model or market improvement and as-of station and forecast mapping. |
| H11 · Finance and macro/Fed | Polymarket observed makers earned +1.00¢ across 5,433 Finance markets. The exploratory macro/Fed slice earned +1.19¢ across 296 markets (95% market-clustered interval +0.54 to +2.65¢) and represented about 85% of Finance maker volume. Contracts can share releases, the data cover two months, and existing maker volume is not our capacity. Keep the original index/FX hypothesis and register macro/Fed separately. Check release-level uncertainty, Kalshi fees, queue share, capital, and absolute dollars before promotion. |

For each hypothesis, retain the CSV index and add one Markdown record with supporting and contrary evidence, mechanism, venue and universe, independent observation unit, data gaps, assumptions, design and holdout, input and code revisions, execution cases, outcomes, failures, next action, owner, and promotion criteria. Use `proposed`, `exploratory`, `validating`, `paper`, `parked`, and `rejected`. Keep failed studies and version changes in Git.

## Execution and acceptance

- Run optimistic, base, and adverse cases on the same decisions. Model arrival and cancel latency, at-touch queue uncertainty, conservative volume-capped trade-through when needed, partial and missed fills, competing orders, stale and invalid books, and fill markouts. For baskets, account for independent legs, failed fills, unwind costs, and differing settlements.
- Assess net dollars per month, independent opportunity frequency, size at worsening fills and prices, peak collateral, cash release, drawdown, and engineering and data costs. Use observed venue volume as context rather than simulated flow the team can capture.
- **Operational acceptance:** Seven days of collection and paper operation, disclosed gaps, forced reconnect and restart, backup restore, and a reproducible paper ledger. This gate measures service reliability.
- **Historical validation:** Freeze the benchmark, independent event or time-block count, effect threshold, holdout, and comparison design. Require the declared hurdle and concentration checks on unseen history.
- **Execution validation:** Base-case dollars and capacity clear the study's hurdle. Adverse drawdown and exposure fit limits. Unknown fees, queue share, or leg risk keep the gate open.
- **Prospective validation:** Freeze the paper configuration and run on unseen data until the declared independent event count and regime coverage are met. Compare observed opportunities and fill proxies with replay assumptions. Material changes reset this test.
- **Capital allocation:** Both owners review downside, realistic capacity and dollar return, and operating cost. An approved request for a later capped pilot requires separate implementation and authorization. Live trading remains disabled.

## GitHub task sequence

| Issue | Owner | Depends on | Acceptance |
|---|---|---|---|
| E1 · Read-only BTC REST recorder | Hugo | None | Time-stamped raw inputs, explicit gaps, bounded runs, settlement and recovery tests, quality report, and one public run. Target 95% coverage in a healthy full window. |
| E2 · Deploy and check the collector | Hugo | E1 | systemd on an approved VM, one day of raw capture, restart and off-host restore, coverage and disk report. |
| E3 · Sequence-safe WebSocket capture | Hugo | E1 and market-data access for the live check | Persist subscription sequence and arrivals, invalidate on gaps, require snapshots to recover, and verify window rollover. |
| D1 · Bounded historical pulls | Hugo | None | Cross-category Kalshi and a small Polymarket sample with cutoff routing, resume, deduplication and known coverage. |
| R1 · Evidence audit and register | Alvaro | None | H1–H11 evidence, separately tracked macro/Fed variant, and one falsifiable lead per research family. |
| R2 · Market-wide shortlist | Alvaro | None for initial snapshot | Rank opportunities, including overlooked categories, by cadence, data need, and test cost. Propose two sprints. |
| D2 · Normalize archives | Hugo | E1 or D1 input | Versioned Parquet and manifests, idempotent export, disclosed gaps, and reproducible DuckDB counts. |
| R3 · Two screening studies | Alvaro | R1, R2, and accessible inputs | Two different research families, reproducible results and frequency/capacity bounds, and park, collect, or preregister decisions. |
| E4 · Deterministic replay | Hugo | D2 | Stable as-of ordering, deterministic decisions, and invalid data excluded from simulated execution. |
| E5 · Accounting and single-leg execution | Hugo, Alvaro specifies reference cases | E4 | Exact fee and ledger fixtures, competing and partial orders, and three case reports from one decision log. |
| E6 · Live paper and daily report | Hugo | E2, E3, E5 | Shared replay and paper broker with operational acceptance. No live orders. |
| E7 · Multi-leg simulation | Hugo and Alvaro | E5 and a promoted study that needs it | Reproduce residual exposure after a missed leg, including unwind costs and timing constraints. |

**Current scope:** E1 only. Move to sequence-safe WebSocket collection promptly after E1 is verified and further work is authorized.
