# Sources still to check: H12 to H17 (and the H11 prior)

Written Sunday 6 December 2026, about 5:30 PM ET. These are bibliography stubs, not literature notes.

`papers/README.md` says: "Check each line against the paper before it moves into the hypothesis table." The eleven existing notes are still seeded and not replicated. The sources below feed H12 to H17 (and the Kalshi Research prior already cited for H11) and have no notes file yet.

**Do not treat the register's paraphrases, or the one-line "claim" column below, as findings.** Those phrases are copied from `research/hypotheses.csv` and `research/hypothesis_audit.md` so a reader knows why the source was listed. They have not been checked against the source in this pass. No abstract, number, or result in this file is newly claimed.

Use the existing note template (`papers/_template.md`): the claim, the data, the method, what we can test, and what does not transfer to Kalshi. Put a checked note next to this list only after the source has been read.

Priority before Gate 2, from the 6 Dec R3 closeout: palashpawar and benw13 (the counter-evidence for H12), then the Kalshi Research calibration paper (already read and cited in PR #4's H11 pre-reg; it still needs a `papers/` note).

## Stub list

| Proposed note file | Source | URL or locator | Feeds | Register / audit phrase (unchecked) | Status |
|---|---|---|---|---|---|
| `kalshi-research-calibration-2026.md` | Kagan and Baiocchi, "Calibration in Prediction Markets: Theory and Evidence", Kalshi Research working paper, August 2026, revised October 2026 | https://kalshi.com/research/kalshi-research-calibration.pdf | H11 prior; H12 (Mentions less calibrated) | Audit: Economics among the better-calibrated categories; Mentions less so. PR #4 quotes the paper's own words on Economics vs Mentions and the Economics Brier path from 0.108 at three months to 0.068 at close (section 4.3.2). That quotation is in the pre-reg, not re-fetched here. | Cited in PR #4; no `papers/` note yet |
| `wsj-kalshi-mentions-desilva-summary.md` | WSJ analysis of 35,000+ Kalshi mention markets, as summarised by a third-party blog | https://www.desilvalawoffices.com/articles/blog/2026/may/the-wsj-found-that-0-1-of-prediction-market-acco/ | H12 | Audit: YES at 50c paid about 40% of the time. This is a law-office blog summary, not the original WSJ article. Locate the original article before any figure is copied into a note. | URL listed in the audit; original not located here |
| `barbosa-cross-category-calibration.md` | Barbosa, cross-category calibration analysis | https://lfpmb.com/articles/cross-category-calibration-analysis | H12 | Audit: low YES overpriced in every category. Author first name, date and venue were not checked here. | URL listed; not read |
| `bot-danmcinerney-kalshi-analysis.md` | DanMcInerney / kalshi-analysis | https://github.com/DanMcInerney/kalshi-analysis/blob/main/README.md | H12 | Audit: NO-side maker the clearest outlier. Commit and date not pinned here. | URL listed; not read |
| `bot-palashpawar-kalshi-earnings-edge.md` | palashpawar / kalshi-earnings-edge | https://github.com/palashpawar/kalshi-earnings-edge | H12 (counter) | Audit and register: an earnings-mention backtest of +4.1c went to -3.6c out of sample. **Check this first.** | URL listed; not read |
| `bot-benw13-mention-maker-fwd.md` | benw13 / prediction-market-research, mention-maker forward test | https://github.com/benw13/prediction-market-research/blob/main/HYPOTHESES_MENTION_MAKER_FWD.md | H12 (counter) | Audit and register: another test found the edge was the spread. **Check this first.** | URL listed; not read |
| `moshrefi-arxiv-2607.14430.md` | Moshrefi, arXiv 2607.14430 | https://arxiv.org/abs/2607.14430 | H15, H17 | Register: 23M Kalshi moneyline trades; combo overpricing grows with leg count. Audit: same paper, calibration turns step-like near expiry (the H17 lead). Title, date and those figures are unchecked here. | arXiv id as in the register; not read |
| `angelini-de-angelis-arxiv-2606.07811.md` | Angelini and De Angelis, arXiv 2606.07811 | https://arxiv.org/abs/2606.07811 | H16 | Register and audit: NBA on Kalshi, prices move about 0.64 for each 1.00 change in a benchmark win probability, with later drift, stronger when liquidity is low. Unchecked here. | arXiv id as in the register; not read |
| *(none yet)* | "Rockets and feathers" lag from wholesale to retail gasoline | Not cited as a paper in the register | H14 | The register states the stylized fact without a bibliographic item. Identify a source, write the citation down, then write a note. Do not invent a paper. | Source not identified |

H13 and H19 are mechanism / data-source leads from the 6 December market survey, not from a paper in this list. H18's FedWatch comparison is a recording task, not a literature note.

## How to clear a row

1. Fetch the source. If the URL is a summary, a README, or a secondary blog, find the primary item and cite that too.
2. Fill `papers/_template.md` under the proposed file name. Every figure in the note is as reported by the authors, or is marked as not found in the source.
3. If a register or audit phrase is wrong or overstated, say so in the note and list a one-line edit to `research/hypotheses.csv` or `research/hypothesis_audit.md`. Do not silently "fix" the number in the stub table.
4. Only then add the note to the table in `papers/README.md` and count it toward the literature workstream.

This file does not itself move any line into the hypothesis table.
