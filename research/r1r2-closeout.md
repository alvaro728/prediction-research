# R1 / R2 closeout (docs only, 6 December 2026)

Written Sunday 6 December 2026, about 5:30 PM ET. Refreshed 8 December 2026 against `origin/main` `860b030`. Draft PR branch: `r1r2-closeout`. Nothing on this branch is merged. No Kalshi or Polymarket test was run, and no new interval was computed. PR #12 (public-repo wording) and PR #14 (literature notes) are on `main`. PR #1 and PR #2 are closed. The `data_sources.md` cutoff fix was not touched. The Perplexity project was read, not written.

## What this branch adds

| File | Closes |
|---|---|
| `research/h11_event_clustered_rerun.md` | R1-1, the event-clustered *plan* for the existing Polymarket Finance sample. The Analyst still owns the H11 pre-reg on PR #4. The re-run itself is not done, and PR #4 already says lock does not wait for it. |
| `docs/register-consistency.md` | R1-4, the consistency check and the exact edits. The edits themselves are listed, not applied, except the literature pointer below. |
| `papers/to-check-h12-h17.md` plus a pointer in `papers/README.md` | R1-5, stubs for sources that still have no note. `papers/` on `main` has 22 notes after PR #14. Moshrefi, Angelini and De Angelis, and Borenstein, Cameron and Gilbert are notes already, so they are not in the stub list. |

## Still open, with owners

| Item | Owner | Note |
|---|---|---|
| R1-1 Kalshi H11 pre-reg and the actual Polymarket-by-event re-run | Analyst (pre-reg is on PR #4); Alvaro owns H11 | Plan is written. Do not start the Kalshi collector from the plan file. |
| R1-2 Approve and merge PR #4; tags `prereg-H12-v1`, `prereg-H13-v1` (and `prereg-H11-v1`) | Alvaro + Hugo | Target Friday 11 December 2026 |
| R1-3 csv status cells after lock (H12, H13, H18, H1 recorder) | Analyst | Listed in the consistency note, items 6–9 |
| R1-4 Apply the listed doc and dashboard edits; republish | Analyst (docs); Alvaro (each republish); Chief of Staff (Perplexity blurb) | Not re-fetched on 8 Dec. The 6 Dec check found the 3 Dec 2026, 7:38 PM ET build |
| R1-5 Read the stubbed sources and write real notes | Analyst | Priority: palashpawar, benw13, then Kalshi Research |
| R1-6 `data_sources.md` cutoff 4 Oct → 7 Oct | Analyst | Already on PR #4; still open on `main` |
| R1-7 Owners for H6, H7, H8, H9, H10, H16 | Alvaro | Assign or park |
| R1-8 H18 kill rule is two FOMC cycles; only 9 Dec falls before Gate 2 | Alvaro | Still open; bundle, do not re-ask |
| R1-9 / R2-1 48-hour scanner `watch` at 60 s for H4/H5 | Hugo | Needs continuous uptime |
| R2-2 H13 data-implied check in the scanner | Hugo | R3 build |
| R2-3 Canonical H18 logger and a 9 Dec snapshot | Data + Hugo | Logger landed on `main` as PR #11 at 5:19 PM ET 6 Dec (derived FedWatch). Confirm 9 Dec coverage on a host that does not sleep. PR #2, the other logger, is closed |
| R2-4 H19 AIS feasibility | Hugo | Deprioritised until H13 is collecting |
| R2-5 Mentions coverage correction in the H12 power section | Analyst | Being folded into PR #4 |
| R2-6 `KXRAIN` 38 cities | Hugo / Analyst | Frozen on PR #4 from the 7 Dec event; no prices |
| R2-7 Sunday-snapshot and paid-settlement biases | Analyst | Already documented in `research/market_discovery.md` |
| Docs that called the repo private | done in PR #12 | `docs/project-status.md` and `docs/dashboard-guide.md` on `main` say public. GitHub visibility was not changed |
| Prior-exposure sign-off, H11 Q1–Q8 defaults, and the other bundled decisions (3, 5, 6, 9, 10 from the R3 list) | Alvaro + Hugo | Do not re-ask in this PR |

## Needs from Alvaro (already open; not re-asked here)

The Chief of Staff asked that decisions 3, 5, 6, 9 and 10 from the R3 list stay bundled for the next brief. Those, plus partner prior-exposure sign-off on PR #4 section 13, still sit with Alvaro. This closeout does not add a new decision, other than the ordinary "merge this draft PR when you are ready."
