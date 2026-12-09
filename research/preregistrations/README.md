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

### Multiplicity (PROPOSED. Approved by Alvaro Hachuel on 2026-12-08; PENDING HUGO'S APPROVAL before the Sunday 13 December 2026 lock)

Amendment 22. 8 December 2026.

Every hypothesis, variant and sensitivity run gets a row in the append-only trial ledger, research/trial_ledger.csv. That includes reported-only, failed and abandoned runs. Rows are only ever added. A correction is a new row that references the old one; no row is edited or deleted. At Gate 2 (2027-01-03), the confirmatory family is H12, H13, H14 and H18, plus any hypothesis preregistered into the family before its holdout is unblinded. The primary test of each family member is reported with its Holm-adjusted p-value next to its raw p-value. Every other ledger entry, the wider backlog, is screened with Benjamini–Hochberg and labelled exploratory. These adjustments add to each hypothesis's own pass/fail kill rule; they don't replace it.

Family-wise alpha: [to be fixed at lock]. BH q: [to be fixed at lock].

#### Per-member p-values (PROPOSED)

H12. `research/preregistrations/H12.md` section 8, this branch at `02a9c88`, says the interval is a "95% two-sided, event-cluster percentile bootstrap, 10,000 resamples, seed 7", and the decision bound is "the lower end of the 95% two-sided event-cluster bootstrap interval". That lower end is the 2.5th percentile of the bootstrap draws, not the 5th. Seed 7. B = 10,000. One-sided p-value for H0: theta <= 0, theta = the primary event-clustered mean P&L, from that same bootstrap: p = (1 + #{theta* <= 0}) / (1 + B). Consistency rule: the kill and the p-value must agree. The lower bound is at or below 0 if and only if p >= 0.025 under this percentile bootstrap. H12's kill rule is not changed here.

H13. `research/preregistrations/H13.md` section 8, this branch at `02a9c88`: "Primary decision is a count, with no test statistic." [primary statistic not yet defined, to be fixed at lock]

H14. `research/preregistrations/H14.md` at commit `4d00f8a` (PR #18, read only). Section 5 primary is the "Mean cost-adjusted Brier gain per market". Section 8: "a 95% event-clustered percentile bootstrap interval (10,000 resamples, seed 7)". Section 9 reads "No Brier gain" as "the 95% event-clustered lower bound on the mean gain is 0 or less." That lower end is the 2.5th percentile, seed 7, B = 10,000. One-sided p-value for H0: mean gain <= 0, from that bootstrap: p = (1 + #{gain* <= 0}) / (1 + B). The lower bound is at or below 0 if and only if p >= 0.025. H14's file is not changed here.

H18. `research/hypotheses.csv` on this branch, H18 `kill_if`: "Gap within combined fees and half spread on 90%+ of daily checks over two FOMC cycles." The same sentence is in `research/hypothesis_audit.md`. No resampling unit is specified. [primary statistic not yet defined, to be fixed at lock]

OPEN (not resolved here): H13 and H18, as above.

## Amendments log

22. 8 December 2026. Multiplicity, proposed. Approved by Alvaro Hachuel. Pending Hugo's approval before the 13 December 2026 lock. The text is in Shared rules. It does not change H11, H12, or H13.

23. 9 December 2026. Lock moved to Sun 13 Dec 2026, approved by Alvaro 2026-12-09, pending Hugo.
