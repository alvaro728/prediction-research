# H12 stage 1 pipeline: data plan and runbook

Built 6 December 2026 (ET) against `research/preregistrations/H12.md` on PR #4, head `da0ca67`. The file is not on `main`, so section numbers below refer to that head. Research only: public data, no key, no order endpoint. **No settlement value, no outcome and no P&L has been read or computed by anything in this PR.** The tests use invented data. The dry run read metadata only.

## What stage 1 is (as pre-registered)

Trades-only retrospective holdout, arm R. One resting 1-contract NO bid per market. Entry is the market's own settled `close_time` minus 25 h, quote `q = 1 - yes_price` of the last trade at or before entry (skip if none), entry YES price in [0.10, 0.90]. Filled in full at `q` by the first trade after entry and before `close_time` minus 2 h with taker side yes and YES price strictly above `1 - q`. Hold to settlement, `pnl = payoff - q - maker_fee`. Event-clustered percentile bootstrap, 10,000 resamples, seed 7. Killed if the 95% lower bound is 0 or less, or removing the best of ten 10c YES-price buckets leaves P&L at or below 0, or one event holds more than 50% of dollar P&L. Failure is reported as "killed, underpowered below ~5c". Stage 1 cannot pass H12.

## (a) Data plan

| Need | Endpoint (public, no key) | Used for |
|---|---|---|
| Fee class | `GET /series?category=Mentions`, `GET /series/fee_changes?show_historical=true`, `GET /events/fee_changes` | Drop non-`quadratic` or multiplier-not-1 series, series with a historical change to a non-quadratic fee, events with a fee override, `DURATION` series |
| Events | `GET /events?series_ticker=T&status=settled&with_nested_markets=true&limit=200` | Event date from the ticker, nested market metadata |
| Cutoff | `GET /historical/cutoff` | Tier routing (`trades_created_ts`, `market_settled_ts`: 2026-10-07T00:00:00Z on 6 Dec) |
| Trades | `GET /markets/trades?ticker=&min_ts=&max_ts=&limit=1000` (live tier), `GET /historical/trades` (before the cutoff) | Quote proxy and fills |
| Settlement | `GET /events/{ticker}?with_nested_markets=true` (guarded) | `result`, only after `--unblind` |

Errata for the pre-registration: section 2 and section 3 cite `GET /events/{t}/fee_changes`. That path returns 404. The documented route is `GET /events/fee_changes` (optional `event_ticker` query). Verified 6 Dec 2026; the list was empty.

**Universe (metadata only).** Every settled `Mentions` market in a kept series whose event ticker carries a `YYMONDD` date code from 7 Oct 2026 through the window end (inclusive), status `finalized` or `settled`, binary. Markets with a void or scalar result cannot be dropped blind; they are dropped after the guarded join and counted in the data-quality table. The builder keeps an allow-list of market fields. `result`, settlement values, every price, bid and ask, `settlement_ts` and `occurrence_datetime` are discarded when the payload is parsed, so none is ever stored. `close_time` is kept because the rule is defined from it (see A1).

**Holdout definition.** Event date (ticker code, America/New_York) at or after 2026-10-07 and at or before the lock date. The dev set (before 7 Oct) is not built here: its markets are on `/historical/markets`, and the brief asked for stage 1 only.

**Trade window per market:** `[open_time, close_time - 2h)`. Trades after the fill cutoff are never requested, so prices from the live event (which reveal the outcome) are not pulled. Markets whose window crosses the cutoff are read from both tiers and de-duplicated by `trade_id`. Raw payloads are stored unchanged.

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
| `h12/simulate.py` | Quote proxy, band, trade-through fill rule in exact micro-dollars |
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

`tests/test_h12_stage1.py`, 30 tests, synthetic data only: simulator edge cases (strict inequality, band edges, entry and cutoff timestamps, taker side, block policy), fee function, P&L, bucket edges, bootstrap determinism and coverage, concentration clauses and degenerate cases, verdict, guard and CLI refusals, universe sanitising (a canary string in a fake result must not survive), fee screen, puller routing and resume, an end-to-end synthetic analysis. `pytest tests/test_h12_stage1.py` passes. The full suite has 3 failures that also fail on unmodified `main` in this environment (`test_e1_export`, `test_kalshi_collector`, `test_polymarket_public`).

## Open ambiguities in the pre-registration

The code does not choose these. A1 to A4 should be settled before the lock; the first four are `Stage1Config` fields or an anchor choice.

- **A1. `close_time` may encode the outcome (most important).** Entry and the fill cutoff are anchored on each market's own settled `close_time`. These markets say they close early when the event occurs (`can_close_early`, all 6,562 are true). In the universe, **40.5% of markets close more than 60 s before the latest close in their event, and 35.6% more than 600 s before**; the median gap is 4 s, the 90th percentile 11.8 h. That is consistent with markets closing when their word is said, in which case `close_time` separates YES from NO markets and the entry time and fill window differ by outcome. I did not test it, because that needs the result join. If true, it is a look-ahead built into the rule, and its direction is unknown. Decide before lock: keep per-market `close_time` as written, or anchor on the event's latest `close_time` (outcome-independent). The universe file keeps `close_lag_vs_event_max_s` so either can be run.
- **A2. Block trades.** Do `is_block_trade` prints count as the last-trade quote and as fills? Set `block_trades` to `include` or `exclude`.
- **A3. Bootstrap population.** Resample only events with at least one fill (the repo's `summarise` convention), or every event in the universe with zero-fill events as empty clusters? Set `bootstrap_population`. This moves the interval.
- **A4. Calendar-week sensitivity.** Week of event date or of entry? Set `week_basis`.
- **A5. Maker fee rounding.** Cent or direct-member precision. Only matters if a series gains a maker multiplier; today the fee is 0. Set `fee_precision`. Note `prlib.fees.series_multipliers` treats a multiplier of 0 as 1.
- **A6. Two thresholds in section 8 and 9.** Section 8 tests at "one-sided alpha 0.05 (lower end of the 90% two-sided interval)"; sections 9 and 14.6 kill on the 95% two-sided lower bound. The pipeline kills on 95% as section 9 says and prints both.
- **A7. Events outside the date-code rule.** 69 events have no `YYMONDD` code. One of them, `KXFEDMENTION-26OCT`, lists 47 settled markets, all closing after 7 Oct, and falls in the period but is excluded by the date rule. 4 settled events carry a code after 6 Dec (`KXEARNINGSMENTIONCBRL-26DEC08`, 10 markets; `KXTRUMPSAYNICKNAME-27JAN01`, 23 markets; two with no markets listed). Also: is the lock date itself inside the window (implemented as inclusive)?
- **A8. Series families.** S2 splits by "earnings call, political speech, other" with no mapping. The report uses `EARNINGS` in the series ticker versus everything else, labelled heuristic.
- **A9. Fill size and field.** A print of any size, even 0.01 contracts, fills the whole 1-contract order, per "in full". The code reads `taker_outcome_side` and falls back to the deprecated `taker_side`. Q9 is answered by Kalshi's trade schema: both sides trade at one price, and `taker_outcome_side = yes` covers buy-YES and sell-NO takers, both of which hit a resting NO bid. Confirm the rule is meant to include sell-NO takers.
- **A10. Ties and staleness.** Same-timestamp trades are ordered by `trade_id` and counted; trades exactly at entry are quotes, not fills. The rule has no limit on how old the last trade may be (the Polymarket analogue used 3 h). The report prints median proxy-quote age.
- **A11. F1 denominator in arm R.** "Eligible (in band, open)" depends on a quote that may not exist. F1 is reported as placed over all universe markets, with the full status table.
- **A12. Concentration edge cases.** A tie for best bucket goes to the lowest bucket; if removing the best bucket leaves no contracts, the clause is treated as firing and labelled. The event share is signed dollar P&L over total.
- **A13. Count of events.** The dry run finds 343 events for 7 Oct to 6 Dec, the research lead's figure. PR #4 section 7 says 344 dated events (a census that did not require settled status).
