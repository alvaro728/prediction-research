# Register consistency check (csv, status doc, dashboard, Perplexity blurb)

Written Sunday 6 December 2026, about 5:30 PM ET. Refreshed 8 December 2026 against `main` `860b030`. Read-only check. Exact edits are listed; they are not applied in this change set, except the stub list in `papers/to-check-h12-h17.md` and the pointer in `papers/README.md`.

PR #12 made the status and dashboard docs say the repo is public. That edit is dropped below. `research/data_sources.md` on `main` still says the historical cutoff was "then 4 Oct 2026". PR #4 already says 7 October 2026. `papers/` has 22 notes after PR #14. `docs/project-status.md` and `docs/dashboard-guide.md` still say 11.

## Sources compared

| Source | What was read | As of |
|---|---|---|
| `research/hypotheses.csv` on `origin/main` (`860b030`; the csv is unchanged since `8d2ae92`) | All 19 rows, owners, status, kill rules | 8 Dec 2026 refresh; H18 logger merge was PR #11 |
| Same file on PR #4 (`da0ca67`) | Only H12 and H13 `kill_if` cells differ | 5:20 PM ET 6 Dec |
| `docs/project-status.md` | Same on `main` and PR #4 | Last updated 6 Dec 2026 |
| `docs/dashboard-guide.md` | Same on `main` and PR #4 | Snapshot date printed as 3 December 2026 |
| `docs/roadmap.md` | H11 line and R1 row | Unchanged by PR #4 |
| Live dashboard https://prediction-research.pplx.app | Page shell and hashed bundle `assets/index-BBH-1GzP.js` (HTTP 200). The bundle embeds `generated_at` `2026-12-04T03:38:13+00:00` (3 Dec 2026, 7:38 PM ET) | Fetched 5:25 PM ET 6 Dec |
| Dashboard regen branch `cursor/dashboard-regen-h1-h19-3d0c` (PR #3) | `dashboard/client/src/data/snapshot.json`, `generated_at` `2026-12-06T21:48:35+00:00` (4:48 PM ET 6 Dec): 19 of 19 hypotheses, 40 of 40 survey rows | Not republished |
| Perplexity Computer project "Prediction Research", uuid `3c1663f3-fc87-45f2-9f96-b9e83ccd4a27` | `projects_list` description only. No session was started and nothing was written | 5:25 PM ET 6 Dec |

## Where they disagree

The live register is `research/hypotheses.csv` on `main` (19 rows, H1 to H19). The public site and the Perplexity blurb still describe an earlier month-one snapshot (H1 to H5 or H1 to H10, survey not started). `docs/project-status.md` says the repo is public (PR #12) and still lists H18 as not yet recording. It still says 11 paper notes.

| Fact | `hypotheses.csv` (`main`) | `docs/project-status.md` | Live dashboard (pplx.app) | `docs/dashboard-guide.md` | Perplexity project description |
|---|---|---|---|---|---|
| How many hypotheses | 19 rows, H1–H19 | H1 to H19 written; audit of H1 to H11 | Workstream 6: "10 of 15 rows written". Gate 2 still "H1 to H5". No H12–H19 cards in the 3 Dec snapshot | "five ideas (H1 to H5)"; "10 of 15"; "five slots are empty" | "hypotheses H1 to H10 with kill rules" |
| Market survey | Not in the csv; the survey file itself is 40 of 40 | 40 of 40, 6 Dec snapshot | "0 of 40 rows filled" | "0 of 40", "Not started" | not mentioned |
| Repo visibility | n/a | "This repo (public)" after PR #12 | Not re-fetched on 8 Dec. On 6 Dec the live bundle's "private" hits were mostly JavaScript private-field helpers | "Repo" opens the GitHub project (public); footer says public (PR #12) | "the prediction-research GitHub repo" (no visibility word). The repo is public |
| H18 recording | Status still "Start recording before 9 Dec. Maker fees apply." Owner Hugo | Open item 6: "start recording CME FedWatch and KXFEDDECISION daily before the 9 December decision" | Not in the 3 Dec snapshot (no "H18" string in the live bundle) | Not in the 3 Dec guide | not mentioned |
| H12 / H13 pre-reg and R3 pick | Both "Not started". `kill_if` on `main` is the pre-amendment text; PR #4 updates both cells | Open item 2: "agree the two experiments (recommended H13 and H12). Write the H12 and H11 pre-registrations" | Not on the live site. Regen snapshot already records the 6 Dec recommendation | Not updated | not mentioned |
| Literature notes | n/a. `papers/` has 22 notes after PR #14 | Still "11 notes, all seeded" | Not re-fetched. The 6 Dec bundle and the regen snapshot said 11 notes, 0 checked | Still "11 notes started, 0 checked" | not mentioned |
| H1 recorder | "Recorder running (REST proxy mode)… 13 of 500 windows" on the csv (3 Dec figures) | Same 13 of 500 in the results list | 13 of 500 | 13 of 500 | not mentioned |

H11 wording is consistent in direction but not in role: the csv and the audit still use the original "index and currency ranges" sentence and describe a retarget to economics and Fed; `docs/roadmap.md` says to keep the original index/FX hypothesis and register macro/Fed separately; PR #4 keeps the register sentence unchanged and freezes the confirmatory list as the ten Economics series, with index/FX left out unless Q1 is changed before lock. That is a documented tension, not a typo. It should not be "fixed" in the csv without Alvaro.

## Exact edits needed

Edits marked **Analyst** or **Alvaro (republish)** are listed only. They are not part of this branch. Edits marked **Chief of Staff** are a draft blurb only; the Perplexity project was not written to.

### Already on `main` (dropped)

- Repo visibility in `docs/project-status.md` and `docs/dashboard-guide.md`. PR #12. PR #1, the mismatch note, is closed. GitHub visibility was not changed.
- Literature notes for the H12–H17 sources that PR #14 added. `papers/` has 22 notes. The stub list no longer includes Moshrefi, Angelini and De Angelis, or an unidentified rockets-and-feathers paper. Borenstein, Cameron and Gilbert 1997 is the H14 note.

### A. `docs/project-status.md` (Analyst)

2. Results list, or open item 6. H18 is no longer "start recording". On `main`, PR #11 merged at 5:19 PM ET 6 Dec: "H18: daily KXFEDDECISION vs derived FedWatch logger". The Data bot reported the first snapshot at 4:47:58 PM ET 6 Dec, 50 rows across 10 `KXFEDDECISION` meetings, with weekday runs about 5:15 PM ET, and FedWatch probabilities **derived** (Yahoo delayed ZQ plus NY Fed EFFR), not official CME. Alvaro's 6 Dec decision was to use that free rebuilt-FedWatch logger. PR #2 is closed. Suggested replacement for item 6: "H18 is recording (first snapshot 4:47:58 PM ET 6 Dec; logger on `main` via PR #11). Evidence is proxy-based (`fedwatch_source = derived_zq`). Official CME FedWatch was not used. Confirm a snapshot on 9 Dec given the sleeping box."
2a. Line 15. `papers/` is 22 notes after PR #14, not "11 notes, all seeded". Do not mark them checked unless each file says so.
3. Open item 2. Alvaro already chose R3 as H13 and H12 and asked to lock PR #4 by Friday 11 December 2026. Replace "agree the two experiments" with that decision, and point at PR #4.
4. Open item 3 can point at `research/h11_event_clustered_rerun.md` for the Polymarket-by-event plan (this branch) and at PR #4 for the Kalshi pre-reg. The re-run itself has not been executed.
5. Optional, after partners confirm: note that Hugo merged `codex/kalshi-market-data-collector` to `main` at 4:36 PM ET 6 Dec with no PR (commit `33bc6f9`), which sits beside the "no merges without Alvaro's yes" rule.

### B. `research/hypotheses.csv` (Analyst, mostly after the Dec 11 lock)

6. After PR #4 is merged, the H12 and H13 `kill_if` cells on `main` must match the pre-reg (event-clustered lower bound; 20 episodes / 3-of-4 weeks). Until then, leave `main` as is so the lock PR stays the source of those sentences.
7. H12 and H13 `status` still say "Not started". After lock, say "pre-registered, not started" (or the wording the Analyst prefers) and point at `research/preregistrations/H12.md` and `H13.md`.
8. H11 `status` should, after PR #4 merges, say that the Kalshi test is pre-registered (draft until tagged) and that the Polymarket interval is still market-clustered until the event re-run is actually run. Do not put a new interval in the csv from a plan.
9. H18 `status` should say recording since 4:47:58 PM ET 6 Dec, proxy-based derived FedWatch, not "Start recording before 9 Dec."
10. Empty `owner` cells, for Alvaro to fill or park: H6, H7, H8, H9, H10, H16.

### C. `docs/dashboard-guide.md` (Analyst, in the same visibility PR or a follow-up after republish)

The guide is a 3 December companion to the live site. After Alvaro approves a republish of the 6 Dec regen snapshot, update at least:

11. Line 3. Snapshot date: 6 December 2026 (or whatever `generated_at` the published build actually has).
12. Line 7. "five ideas (H1 to H5)" → the register is H1 to H19; month-one Gate 2 still emphasises H1–H5 plus the R3 tests H13 and H12.
14. Line 63. Gate 2 is no longer only "H1 to H5".
15. Lines 65–66 and 76, 79. "10 of 15" → "19 of 19"; "0 of 40" / "Not started" → "40 of 40", filled 6 Dec. Line 78 still says "11 notes started"; `papers/` has 22.

### D. Live dashboard (Alvaro must approve each republish)

17. The site at https://prediction-research.pplx.app is still the 3 Dec 2026, 7:38 PM ET build: 10 of 15 hypotheses, 0 of 40 survey rows, Gate 2 worded as H1 to H5. PR #3 already regenerates a 6 Dec snapshot with 19 of 19 and 40 of 40, workstream 1 still saying "Private repo", and open items that are themselves already stale on H18 and on the R3 decision. Republish only with Alvaro's yes, and prefer a snapshot regenerated after the H18 and R3 status edits so the public site does not immediately fall behind again.

### E. Perplexity Computer project blurb (Chief of Staff; draft only, not written)

Current description, read from `projects_list`:

> Month-one Kalshi research with Hugo: hypotheses H1 to H10 with kill rules, the prediction-research GitHub repo, the public dashboard and the Polymarket data plan.

Suggested replacement:

> Month-one Kalshi research with Hugo. Hypotheses H1 to H19 with kill rules, R1 audit and R2 market survey (40 of 40, 6 Dec 2026), the public GitHub repo alvaro728/prediction-research, the dashboard at https://prediction-research.pplx.app, and the Polymarket data plan. Research only; no trading.

Do not start a Perplexity session to apply this.

### F. Intentionally not edited here

18. `research/data_sources.md` cutoff (4 Oct on `main`, 7 Oct on PR #4). Analyst already has this on PR #4.
19. Repo visibility on GitHub. Alvaro decided 6 Dec that the repo stays public and that the docs should be fixed via PR, no merge without his yes.
20. `docs/roadmap.md` H11 "keep the original index/FX hypothesis and register macro/Fed separately." Reconcile with PR #4 Q1 only if Alvaro wants that sentence changed before lock.

## Open pull requests this check touched (none were merged)

As of 8 December 2026, PR #12 (public-repo wording) and PR #14 (H12–H17 literature notes) are merged. PR #1 (visibility-doc note) and PR #2 (the other H18 logger) are closed. PR #11 (the derived-FedWatch logger) is on `main`. Still open when this note was refreshed: #3 (dashboard regen), #4 (H11/H12/H13 pre-regs; lock target 11 Dec), #5 (H1 always-on recorder), #6 (Polymarket official API sample), and #13 (H2 bid/ask event-clustered rerun). Later draft PRs are not part of this check.
