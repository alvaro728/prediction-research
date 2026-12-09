# Pre-registrations

A pre-registration fixes the test before anyone looks at its result: the universe, the data, the entry and exit rules, the cost model, the statistic, the sample size and the kill rule.

| Hypothesis | Owner | Status | File |
|---|---|---|---|
| H14 AAA gas prices lag wholesale | Alvaro | DRAFT, not locked. R3 standby for H13 | [H14.md](H14.md) |

H11, H12 and H13 pre-registrations live in PR #4 (`prereg/h12-h13-r3`) and should be added to this table when that PR is merged. This branch is based on current `main` and adds only H14, to avoid overlapping those files.

## Lock procedure

1. A pre-registration is **DRAFT** until the hypothesis owner and the other partner both approve the PR that adds it.
2. **LOCKED** means the PR is merged to `main` and a tag `prereg-<H>-v1` points at the merge commit. The tag's commit time is the lock time. Nothing after that time may change sections 1 to 11 of the file.
3. Corrections go in the Amendments log at the bottom of the file, with date and reason, and never rewrite earlier text. A change made after outcome data was seen is labelled **post-hoc** and the result it affects cannot be used to keep or kill the hypothesis.
4. Open questions in section 12 are resolved by editing the PR before it merges. A question still open at lock time is closed in its default form, and the default is the one printed in the file.
5. Results go in a separate file, `research/results/<H>.md` (not in this folder), that quotes the registered metric and kill rule unchanged.

## Shared rules used by every file here

- Prices in dollars, edge in cents per contract, one decimal. Brier gain is in Brier points (0 to 1).
- Fee formulas are Kalshi's published schedule (see each file for the URL and fetch date). `prlib/fees.py` implements them.
- Standard error and CI: event-clustered. Bootstrap seed 7 and 10,000 resamples, as in `research/recluster_h2_h3.py`.
- Real bid and ask from the order book or market quote at decision time. Candle closes and last prices are never used as a quote. A trade-VWAP stand-in, where no book exists, is labelled a proxy.
- Fillability or quote availability is reported next to every primary figure, and markets that cannot be evaluated stay in the denominator of that standing metric.
