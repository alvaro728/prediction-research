# H12 stage 1 pipeline: data plan and runbook

Built 6 December 2026 (ET) against `research/preregistrations/H12.md` on PR #4. The anchor and A5–A13 below follow that file at head `eef3931` (7 December 2026). Section numbers refer to that head. Research only: public data, no key, no order endpoint. **No settlement value, no outcome and no P&L has been read or computed by anything in this PR.** The tests use invented data. The dry run read metadata only.

## What stage 1 is (as pre-registered)

Trades-only retrospective holdout, arm R. One resting 1-contract NO bid per market. For every market in an event, entry is the event's latest settled market `close_time` minus 25 hours, the same timestamp for every market in the event. A market's own `close_time` is not the anchor. Quote `q = 1 - yes_price` of the last trade at or before that timestamp (a trade at the timestamp can set the quote and cannot fill; skip if none), entry YES price in [0.10, 0.90]. Filled in full at `q` by the first trade after entry and before the event's earliest settled market `close_time` minus 2 hours with `taker_outcome_side = yes` and YES price strictly above `1 - q`. A cutoff at the event's earliest close minus 4 hours is reported as a sensitivity only; it does not decide the stage-1 kill. Hold to settlement, `pnl = payoff - q - maker_fee`. Event-clustered percentile bootstrap, 10,000 resamples, seed 7. Killed if the 95% lower bound is 0 or less, or removing the best of ten 10c YES-price buckets leaves P&L at or below 0, or one event holds more than 50% of signed dollar P&L. Failure is reported as "killed, underpowered below ~5c". Stage 1 cannot pass H12.

## (a) Data plan

| Need | Endpoint (public, no key) | Used for |
|---|---|---|
| Fee class | `GET /series?category=Mentions`, `GET /series/fee_changes?show_historical=true`, `GET /events/fee_changes` | Drop non-`quadratic` or multiplier-not-1 series, series with a historical change to a non-quadratic fee, events with a fee override, `DURATION` series |
| Events | `GET /events?series_ticker=T&status=settled&with_nested_markets=true&limit=200` | Event date from the ticker, nested market metadata |
| Cutoff | `GET /historical/cutoff` | Tier routing (`trades_created_ts`, `market_settled_ts`: 2026-10-07T00:00:00Z on 6 Dec) |
| Trades | `GET /markets/trades?ticker=&min_ts=&max_ts=&limit=1000` (live tier), `GET /historical/trades` (before the cutoff) | Quote proxy and fills |
| Settlement | `GET /events/{ticker}?with_nested_markets=true` (guarded) | `result`, only after `--unblind` |

Errata for the pre-registration: section 2 and section 3 cite `GET /events/{t}/fee_changes`. That path returns 404. The documented route is `GET /events/fee_changes` (optional `event_ticker` query). Verified 6 Dec 2026; the list was empty.

**Universe (metadata only).** Every settled `Mentions` market in a kept series whose event ticker carries a `YYMONDD` date code from 7 Oct 2026 through the window end (inclusive), status `finalized` or `settled`, binary. Undated events and events dated after the window are excluded (A7). Markets with a void or scalar result cannot be dropped blind; they are dropped after the guarded join and counted in the data-quality table. The builder keeps an allow-list of market fields. `result`, settlement values, every price, bid and ask, `settlement_ts` and `occurrence_datetime` are discarded when the payload is parsed, so none is ever stored. `close_time` is kept because the event-level anchors are defined from settled closes (A1). An open market's `close_time` does not move the anchor.

**Holdout definition.** Event date (ticker code, America/New_York) at or after 2026-10-07 and at or before the lock date. The dev set (before 7 Oct) is not built here: its markets are on `/historical/markets`, and the brief asked for stage 1 only.

**Trade window per market:** from `open_time` through the later of the event-level entry and the event-level fill cutoff, with a trade at the entry timestamp included. Entry is the event's latest settled `close_time` minus 25 hours. The fill cutoff is the event's earliest settled `close_time` minus 2 hours. The minus 4 hour sensitivity cutoff is earlier, so the same window covers it. The 6 Dec dry run recorded a within-event close gap of `max_s` 2582661 (about 29.9 days) in `research/dryrun/h12-stage1-2026-12-06/universe_manifest.json`. A window that ended at that market's own `close_time` minus 2 hours would end before entry. Markets whose window crosses the historical cutoff are read from both tiers and de-duplicated by `trade_id`. Raw payloads are stored unchanged. When entry is earlier than the fill cutoff, nothing after that cutoff is requested.

**Storage** (under `data/h12/stage1/<run>/`, git-ignored by the existing `data/*` rule; commit only manifests and the result file):

```
universe_events.parquet, universe_markets.parquet, universe_manifest.json   # metadata, hash, cutoff, fee screen
trades/<MARKET>.jsonl.gz, trades_manifest.jsonl                            # raw trades, per-market sha256, requests
fills.parquet, blind_report.md                                              # simulator output, no outcomes
settlements.jsonl, unblind_receipt.json, H12-stage1-result.md              # only after --unblind
```

**Rate limits.** Unauthenticated limits are undocumented ("separate limits ... back off on 429", `mechanics/sources/rate_limits.md`). The client (`prlib.kalshi.Kalshi`, `authenticate=False`) spaces requests 0.25 s per worker and backs off on 429. The dry run's roughly 1,000 requests drew 4 HTTP 429s in one of three runs, all absorbed by backoff. Default 2 workers.

**Dry run, 6 Dec 2026, 5:41 PM ET** (`research/dryrun/h12-stage1-2026-12-06/`):

| Item | Value |
|---|---|
| Series listed / kept | 502 / 499 (3 `DURATION` series dropped; all 499 are `quadratic`, multiplier 1; no event overrides; none of the 107 historical series fee changes moves a Mentions series off quadratic) |
| Settled events with a date code, 7 Oct to 6 Dec | **343 events, 6,562 markets, 203 series** (142 earnings-call events, 201 other). Latest event date in the set: 3 Dec. Universe hash `d4507dcd...8e8ca5`, identical on two runs |
| Events per ISO week, 41 to 49 | 17, 43, 52, 73, 61, 42, 29, 9, 17 |
| Not in the universe | 3,730 dev events, 69 undated events, 4 events dated after 6 Dec (A7) |
| Pull size | 7,738 requests minimum (one per market plus 1,176 markets that open before 7 Oct and need the historical tier); 7,748 to 8,251 if trades per market are in line with the global tape (mean 308 or median 40 contracts per trade; the 59.0M contracts of lifetime volume bound the trade count at 190k to 1.5M) |
| Request latency | 0.245 s median (5 pages of 1,000 trades from the global tape; Mentions trades were not read) |
| **Estimated pull time** | 32 to 34 min at 1 worker, 16 to 17 min at 2, 11 min at 3 if the limiter allows it. Plan 20 to 40 min at 2 workers allowing for 429 backoff |
| Rest of the run | universe rebuild about 2.5 min, simulation and bootstrap under 1 min, settlement fetch (343 event calls) about 2 min. About one hour end to end |

## (b) Code

| Module | Role |
|---|---|
| `h12/config.py` | Frozen constants from the pre-registration and `Stage1Config` for the open choices (all `None`, run refuses until set) |
| `h12/guard.py` | Gate: clock at or after 2026-12-11 00:00 ET and tag `prereg-H12-v1` present; unblind off by default, opened once, rerun needs a logged reason. No override flag or env var |
| `h12/universe.py` | Universe builder, field allow-list, fee screen, date parsing, diagnostics |
| `h12/pull.py` | Trade puller, tier routing, atomic per-market files, resume |
| `h12/simulate.py` | Event-level anchors, quote proxy, band, trade-through fill, 4h sensitivity, exact micro-dollars |
| `h12/fees.py` | Maker fee `round_up(M_maker * 0.0175 * C * P * (1-P))` through `prlib.fees`; 0 for every market in the frozen universe |
| `h12/stats.py` | P&L, ratio-of-sums by event, bootstrap (same draw scheme as `polymarket.analyze.boot`, 10,000, seed 7), CR1 SE, buckets, concentration, verdict |
| `h12/report.py`, `h12/stage1.py` | Blind and unblinded reports, command line |

```bash
python -m h12.stage1 dryrun      --window-end 2026-12-06 --out data/h12/stage1/dryrun   # works any time, metadata only
# after the lock (tag prereg-H12-v1 exists and it is 11 Dec or later); fill h12/stage1_config.json first
python -m h12.stage1 universe    --window-end tag --out data/h12/stage1/run
python -m h12.stage1 pull-trades --out data/h12/stage1/run
python -m h12.stage1 simulate    --out data/h12/stage1/run      # blind: statuses and fill counts, no outcomes
python -m h12.stage1 unblind --unblind --out data/h12/stage1/run   # settlement join, once
```

Stricter than the brief: `universe`, `pull-trades` and `simulate` for the holdout are behind the same gate, because section 10 says holdout R is opened once, after lock, by one run of the frozen script, and pulling its prices earlier would open it. If Alvaro prefers to pre-pull on 10 Dec (prices only, no outcomes), the gate call in `stage1._gate` is the one line to change, and that should be logged in the amendments.

## (c) Tests

`tests/test_h12_stage1.py`, 51 tests, synthetic data only: event-level anchors, the 4h sensitivity, a pull window that still covers entry when closes are weeks apart, `taker_outcome_side` (buy-YES and sell-NO), zero-size prints, fee rounding, signed concentration, guard and CLI refusals, universe sanitising, and an end-to-end synthetic analysis. `pytest tests/test_h12_stage1.py` passes (51 passed). The full suite was not re-run. The previous note recorded 3 failures on unmodified `main` (`test_e1_export`, `test_kalshi_collector`, `test_polymarket_public`).

## Resolved in PR #4 (`eef3931`) and still open

A1 and A5–A13 are resolved in `research/preregistrations/H12.md` at PR #4 head `eef3931`. The pipeline follows that wording. A2, A3 and A4 are set in `h12/stage1_config.json` to the printed defaults, so the run does not refuse on those three.

- **A1. Resolved, event-level anchor (amendment 18).** Entry is the event's latest settled market `close_time` minus 25 hours, for every market in the event. Fills stop at the event's earliest settled market `close_time` minus 2 hours, for every market in the event. A minus 4 hour cutoff is reported as a sensitivity and does not decide the kill. Settled includes void and scalar results. Those closes move the anchor. P&L and the kill sample keep only markets whose result is `yes` or `no`. The 6 Dec dry run, metadata only, found that 40.5% of markets close more than 60 s before the latest close in their event, and 35.6% more than 600 s before. The universe still stores `close_lag_vs_event_max_s`.
- **A2. Block trades excluded.** `block_trades` is `exclude`. `simulate_market` does not default to include; the argument is required.
- **A3. Filled events are the primary interval.** The every-settled-event interval is also reported. An event with no order or no fill counts as zero P&L in that row and does not decide the kill.
- **A4. Calendar week is the event date.** `week_basis` is `event_date`.
- **A5. Resolved, cent rounding decides.** If a maker multiplier ever appears, the primary fee rounds up to the cent. Direct-member rounding is reported beside it and does not decide. Today the fee is 0. `fee_precision` in the config file is not a run blocker. `prlib.fees.series_multipliers` still treats a stored multiplier of 0 as 1; that does not change today's universe.
- **A6. Resolved, 95% throughout.** The kill, the test and the S1 labels use the 95% event-clustered interval. A 90% interval is not used for the decision. The report still prints the 90% column and says so.
- **A7. Resolved, exclude undated and future-dated events.** A suffix or prefix around one valid `YYMONDD` is parsed, including a digit sitting against the code (`26MAR162000VENITA`, `26OCT15B`, `DJT26MAR17`). Zero or several valid codes are excluded. The results file lists every embedded ticker and whether it was parsed or excluded. The day is not taken from `close_time`. The lock date itself is inside the window. The 6 Dec dry run listed 69 undated events and 4 events dated after 6 Dec, including `KXFEDMENTION-26OCT` (47 markets), `KXEARNINGSMENTIONCBRL-26DEC08` (10 markets) and `KXTRUMPSAYNICKNAME-27JAN01` (23 markets).
- **A8. Resolved, heuristic family.** A series ticker containing `EARNINGS` is an earnings call. Everything else is other. Political speech is not assigned. The split is labelled as a heuristic and is not fit from P&L.
- **A9. Resolved, `taker_outcome_side`.** The field is `taker_outcome_side`, not `taker_side`. `yes` is a taker who bought YES or sold NO, and both count as a trade-through of a resting NO bid. Any `count_fp` above zero, including 0.01, fills the one contract. The print size is not a weight. A missing `taker_outcome_side` is an error; the deprecated `taker_side` is not a fallback.
- **A10. Resolved, ties and the entry timestamp.** Same `created_time` is ordered by `trade_id` for the kill. A trade at the entry timestamp sets the quote and cannot fill. A seed-7 shuffle is reported beside the primary, with its theta and 95% lower bound. Before that permutation, ties are sorted into ascending `trade_id`, not API order, so the shuffle can be rebuilt from stored trades. The differs flag is set only when the shuffle changes whether an order is placed, whether it fills, or the fill price. A quote change on an order that stays unfilled does not count, and neither does a different trade id at the same price. When no market has a timestamp tie, the shuffle result equals the primary and zero markets are flagged. The shuffle does not decide the kill. There is no maximum quote age. Median quote age is reported.
- **A11. Resolved, F1 denominator.** F1 is yes/no orders divided by every market in the settled universe. F2 is yes/no fills divided by yes/no orders. Void and scalar markets are counted separately and are not orders, fills, or part of the F2 denominator. The in-band share among markets that had a quote is reported beside F1.
- **A12. Resolved, signed dollar P&L.** The concentration clauses run only when total dollar P&L is positive. The event share is that event's signed dollar P&L over the total. More than 50% does not fire at exactly 50%. A tie for the best bucket drops the lower YES-price bucket. If dropping it leaves no contracts, the clause fires and is labelled.
- **A13. Resolved, 343 settled events.** Stage 1 uses the dry run's 343 settled events for 7 Oct to 6 Dec, not the earlier 344, which did not require settled status. This note does not re-count them.
- **Historical cutoff.** The dev/holdout split stays 7 October 2026. If `/historical/cutoff` reports another date at run time, the results file records that value and does not move the split.
- **Fewer than 2 filled events.** The verdict is `INSUFFICIENT`. The 95% lower bound is not above 0, so it counts as a kill. It is not reported as a bare NaN.
