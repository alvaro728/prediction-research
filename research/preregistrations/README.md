# Pre-registrations

A pre-registration fixes the test before anyone looks at its result: the universe, the data, the entry and exit rules, the cost model, the statistic, the sample size and the kill rule. It is the written version of the rule in `AGENTS.md` (on the `codex/kalshi-market-data-collector` branch): freeze the universe, observation unit, cost model and promotion criteria before the holdout opens, tune only on earlier data, and confirm any change on fresh data.

| Hypothesis | Owner | Status | File |
|---|---|---|---|
| H11 macro and Fed longshots | Alvaro | DRAFT, not locked. Post-hoc origin | [H11.md](H11.md) |
| H12 NO-side maker in Kalshi mention markets | Alvaro | DRAFT, not locked | [H12.md](H12.md) |
| H13 partly observed outcomes (TSA, weather, YouTube) | Hugo | DRAFT, not locked | [H13.md](H13.md) |

H11 reuses this layout. It was chosen after Polymarket results had already been seen. That file says so, and it says which periods were examined.

## Lock procedure

1. A pre-registration is **DRAFT** until the hypothesis owner and the other partner both approve the PR that adds it.
2. **LOCKED** means the PR is merged to `main` and a tag `prereg-<H>-v1` points at the merge commit. The tag's commit time is the lock time. Nothing after that time may change sections 1 to 11 of the file.
3. Corrections go in the Amendments log at the bottom of the file, with date and reason, and never rewrite earlier text. A change made after outcome data was seen is labelled **post-hoc** and the result it affects cannot be used to keep or kill the hypothesis.
4. Open questions in section 12 are resolved by editing the PR before it merges. A question still open at lock time is closed in its default form, and the default is the one printed in the file.
5. Results go in a separate file, `research/results/<H>.md` (not in this folder), that quotes the registered metric and kill rule unchanged.

## Shared rules used by every file here

- Prices in dollars, edge in cents per contract, one decimal.
- Fee formulas are Kalshi's published schedule (see each file for the URL and fetch date). `prlib/fees.py` implements them.
- Standard error and CI: event-clustered. Bootstrap seed 7 and 10,000 resamples, as in `research/recluster_h2_h3.py`.
- Real bid and ask from the order book or market quote at decision time. Candle closes and last prices are never used as a quote.
- Fillability is reported next to every P&L figure, and zero-fill opportunities stay in the denominator.
- `power.py` regenerates the power and operating-characteristic tables in the three files. It reads no market data.
