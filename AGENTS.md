# Agent instructions for Prediction Research

## Mandate and scope

Discover, validate, and eventually monetize sustainable prediction market edges with a small, two-person operation. Explore statistical, structural, informational, microstructure, on-chain, cross-market, and cross-asset opportunities. Prioritize reliable evidence and realistic net dollars over impressive dashboards or extra functionality. Rank ideas by independent opportunity frequency, executable capacity, capital use, downside, and operating cost.

Use [the approved roadmap](docs/roadmap.md) for sequencing and [the hypothesis register](research/hypotheses.csv) for research status. The user's current authorization defines implementation scope.

## Research and reproducibility

- Version hypotheses, assumptions, experiments, and failures in Git. Freeze the universe, benchmark, independent observation unit, cost model, and promotion criteria before opening the chronological holdout. Tune on earlier data, account for multiple comparisons, and use fresh data to confirm any change informed by holdout results.
- Replay only information available at decision time. Use arrival timestamps, as-of joins, and original release vintages. Keep settlement outcomes separate from strategy inputs. Respect historical contract membership and rules. Label unavailable timestamps and limit claims when point-in-time history cannot be reconstructed.
- Preserve raw payloads and trace normalized records to source, timestamps, sequence, and rule versions. Use subsecond UTC and monotonic durations. Report gaps, stale or malformed records, and incomplete settlements explicitly. Keep observed, proxy, simulated, and official values distinguishable. Record code and data revisions, coverage, configuration, and seeds needed to reproduce each result.
- Separate exploratory findings, independent historical validation, execution validation, and prospective paper validation. Operational uptime measures reliability. Report uncertainty using independent events or time blocks, and disclose concentration in any event, category, or regime.

## Backtesting and execution

- Use fixed-point accounting and the fee schedule and rounding rules in effect for each venue, contract, and fill. Use available book depth, spreads, and plausible slippage. Historical prints alone cannot establish executable quotes or fills.
- Run optimistic, base, and adverse scenarios from the same decisions. Model order and cancel latency, queue uncertainty, competing orders, and partial or missed fills. Reject stale or sequence-invalid quotes. For baskets, model each leg separately, including failed legs, unwind costs, and residual exposure.
- Report net dollars, independent opportunities, fill rates including zero-fill opportunities, executable capacity, capital lockup, and drawdown alongside per-contract results.

## Architecture and coding

- Keep one modular Python application with shared strategy, simulated execution, risk, and accounting logic for replay and live paper. Strategies receive read-only inputs and emit order intents. Use Parquet and DuckDB for research, SQLite for operational state, and a small Linux VM only after deployment approval.
- Reuse existing code and formats. Keep changes small, readable, and compatible with supported CLIs and fixtures. Follow Python 3.12, `requirements.txt`, and CI. Add dependencies or services only for a concrete need. Keep discovery market-wide and inexpensive, with continuous depth limited to approved watchlists.
- Use a dedicated feature branch and one scoped issue per PR. Preserve unrelated work. Hugo owns engineering and data quality, and Alvaro owns experiments and statistical validation. Both review promotion and risk decisions. Get explicit authorization before pushing, merging, or provisioning infrastructure.
- Test changed behavior through its normal entry point. Cover relevant failure cases such as missing data, reconnects, rounding, and restart. Run the relevant pytest suite and the full suite for shared paths. Document verification commands, actual results, and limitations. Never fabricate data, results, test outcomes, or working functionality. Label fixtures and simulations clearly and report blocked checks honestly.

## Credentials and live-trading boundary

- Keep research, paper trading, and live execution separate. Research and paper processes use public data or read-only credentials and have no access to trading credentials or live order submission.
- Keep keys, PEM files, and tokens outside Git, logs, outputs, and prompts. Use least privilege. Keep raw captures and SQLite operational state out of Git.
- Live execution is disabled by default. Never access trading credentials, enable a live route, or submit, amend, or cancel a real order without explicit authorization for that action. Approval of a strategy, replay, or paper run grants no live authorization.
