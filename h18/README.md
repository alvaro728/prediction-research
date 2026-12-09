# H18 — Kalshi KXFEDDECISION vs CME FedWatch daily logger

Daily snapshot of open Kalshi Fed-decision markets against FedWatch-style
probabilities implied by 30-Day Federal Funds futures. Research only: the
script never authenticates to Kalshi, never places orders, and never prints
or stores API keys.

## How to run

```bash
cd /workspace/prediction-research
venv/bin/python h18/log_fed.py
```

Each run appends one row per open `KXFEDDECISION` market to:

- `data/h18/fed_log.csv`
- `data/h18/fed_log.parquet`

and overwrites a human-readable `data/h18/last_run.json`.

If the CSV already on disk has a different header, the script rewrites the
file with the union of the old and new columns (new columns first) instead
of appending a row that would shift fields out of alignment.

## Chain continuity

On announcement day Kalshi finalizes that meeting's `KXFEDDECISION` event, so
it drops out of the open-event list. The latest EFFR is still the pre-decision
print: EFFR for date D is published on D+1, and the new target takes effect on
D+1. Seeding the next meeting from that EFFR folds the decision into the next
meeting. On 2026-12-09 that set January 2027's `s_pre` to 3.89 instead of about
4.14.

**Carry rule.** A past meeting stays in the FedWatch chain while
`meeting_date >=` the EFFR effective date, it is before the first still-open
meeting, and its date is not in the future. Dates come from finalized or closed
`KXFEDDECISION` events, with `KNOWN_MEETING_CALENDAR` as the secondary source.
Only open markets are written to `fed_log.csv`.

**Contract-seed fallback and unseeded guard.** If a carried meeting cannot be
computed, the next meeting is seeded from the implied rate of the dropped
meeting's month contract (same anchor and inversion rules as the bootstrap,
including the month-average rate when fewer than 7 post-change days remain). A
seed more than 1.00 percentage point from the pre-decision EFFR is rejected. If
no seed is credible, the run is marked `unseeded` and FedWatch probabilities
are left missing.

**`--dry-run`.** Live data, no append:

```bash
venv/bin/python h18/log_fed.py --dry-run
```

This runs the full computation, writes `data/h18/dry_run/`, and prints counts
only. It does not append to `fed_log.csv`, the parquet, `last_run.json`, or
the chain sidecar.

**Sidecar.** Each normal run appends one row to `data/h18/fed_chain_log.csv`
and stores the same record on `last_run.json` under `"chain"` (seed method,
chain meetings, carried sources, EFFR, and the first open meeting's `s_pre`).
The main CSV schema is unchanged. The sidecar is runtime output and is not
committed.

**Exclusions.** `data/h18/fed_log_exclusions.csv` lives on the research box and
is not committed. It flags run `2026-12-09T17:24:39-05:00` for
`KXFEDDECISION-27JAN` as an artifact (January seeded from the pre-decision
EFFR).

**Regression test.** No network:

```bash
pytest -q h18/test_chain_regression.py
# or
venv/bin/python h18/test_chain_regression.py
```

`pytest -q` collects this file (`pytest.ini` `testpaths` includes `h18`).
Comparisons that rebuild the 2026-12-08 and 2026-12-09 rows read
`data/h18/fed_log.csv`. The committed copy does not include those runs, so
those tests skip. The carry-rule boundaries and the contract-seed / unseeded
fallback still run.

## Recommended cadence

**5:15 PM Eastern (17:15 America/New_York), weekdays.**

30-Day FF futures have a daily trading break at 4:00 PM CT (5:00 PM ET). A
5:15 PM ET run picks up that session’s last Yahoo delayed quote and a Kalshi
book taken a few minutes later. On this workbench the clock is America/Los_Angeles,
so the equivalent cron is 2:15 PM Pacific:

```
15 14 * * 1-5 cd /workspace/prediction-research && venv/bin/python h18/log_fed.py >> data/logs/h18.log 2>&1
```

Skip weekends and US market holidays; a weekend run (like the first snapshot
on Sunday 6 Dec 2026) simply reuses Friday’s futures close. If an official
CME FedWatch End-of-Day API token is added later (`CME_FEDWATCH_TOKEN`, never
commit it), shift the job to **9:00 PM ET** — official EOD forecasts publish
at 01:45 UTC (8:45 PM ET in winter).

This must be logging before the 9 Dec 2026 FOMC meeting.

## Sources

| Feed | Role | Access from this host (tested 6 Dec 2026) |
|---|---|---|
| Kalshi public market-data API (`https://api.elections.kalshi.com/trade-api/v2`) | Open `KXFEDDECISION` events and markets: yes bid/ask/last, size, volume, open interest, ticker, strike, meeting date | Works, no auth. Reuses `prlib.kalshi.Kalshi` when that package is on `PYTHONPATH`, otherwise this workbench’s `kalshi.client.KalshiPublicClient`. |
| NY Fed Markets Data API (`/read?productCode=50&eventCodes=500`) | Official EFFR and target range | Works. Latest print used in the first run: EFFR 3.89% on 2026-12-03, target 3.75–4.00. |
| Yahoo Finance chart API, symbols `ZQ{M}{YY}.CBT` | Delayed 30-Day Fed Funds futures prices (the same contracts FedWatch is built from) | Works. Front December 2026 contract `ZQZ26.CBT` last was 95.93 as of Fri 4 Dec 2026, 4:59:59 PM ET. |
| Official CME FedWatch API (`https://markets.api.cmegroup.com/fedwatch/v1/forecasts` and `/fedwatch_rt/v1/forecasts/latest`) | Official probabilities | HTTP 401 without a paid OAuth entitlement (EOD is advertised at $25/month). Not used. |
| cmegroup.com FedWatch page, CmeWS quotes/settlements, FTP settle files | Official tool / official settlement files | HTTP 403 from this host (“IP address is blocked due to suspected web scraping”). Not used; the logger does not try to evade that block. |
| Investing.com Fed Rate Monitor, CNBC, Barchart, FRED API (no key) | Cross-checks / alternatives | Investing.com HTML loaded (a republished futures calculator, not a documented API). CNBC 404, Barchart WAF challenge, FRED API needs a key and the public CSV timed out. Not used in the logger. |

**FedWatch column status: derived, not official.** When the NY Fed and Yahoo
feeds both succeed, the script computes *per-meeting action* probabilities
from the ZQ curve and EFFR using CME’s published FedWatch method (month-average
identity A = (N·S + M·E)/D, announcement day counted as pre-change, continuity
of the post-rate into the next meeting). When a month with no FOMC meeting sits
between two meetings, that contract is used as the post-rate anchor; otherwise
E is inverted from the meeting-month contract only if enough post-change days
remain (M ≥ 7). Unstable inversions are flagged missing rather than published.
`fedwatch_prob` is the incremental split at that meeting (hold / cut or hike
25 bp / 50 bp+ tail), which is what Kalshi’s KXFEDDECISION contracts settle on
— not the cumulative target vs today’s target. `fedwatch_outcome` names that
same bucket (it equals `outcome`). On the first snapshot the derived 0.985 for
9 Dec 2026 is Hike 25bps, the same question as the Kalshi market title
“Will the Federal Reserve Hike rates by 25bps at their December 2026 meeting?”
(`KXFEDDECISION-26DEC-H25`). Rows are labelled `fedwatch_status=derived_ok`
(or `derived_partial`) and `fedwatch_source=derived_zq`. The long methodology
sentence is `fedwatch_source_detail`, not `fedwatch_source`. If either feed fails,
Kalshi rows are still appended and FedWatch fields are left empty with
`fedwatch_missing=true` and a reason — numbers are never invented.

A one-time check against Investing.com’s republished table (updated 5 Dec 2026
12:35 AM EST, future price 95.930) gave 98.2% on 4.00–4.25 and 1.8% on
4.25–4.50 for the 9 Dec 2026 meeting. The logger’s first computed values for
that meeting were about 98.5% hike 25 bp and 1.5% hike >25 bp — close on the
front meeting, not a certified match to the official QuikStrike tool.

Optional upgrade: export `CME_FEDWATCH_TOKEN` (keep it off the repo). The
script will probe the official API and report the result; it will not print
the token. Until that probe returns 200, the derived path stays in use.

## Fields

One row per market per run. Prices are in dollars (0.97 = 97¢).

| Field | Meaning |
|---|---|
| `run_ts_utc`, `run_ts_et` | Run timestamp in UTC and America/New_York |
| `event_ticker`, `market_ticker`, `meeting_date`, `meeting_label` | Kalshi event/market and FOMC date (from `strike_date`, converted to ET) |
| `outcome`, `outcome_side`, `outcome_bps`, `custom_strike` | Mapped bucket: Cut >25bps, Cut 25bps, Hold, Hike 25bps, Hike >25bps |
| `outcome_label` | `outcome` plus the market ticker, e.g. `Hike 25bps (KXFEDDECISION-26DEC-H25)` |
| `kalshi_market_title` | Kalshi market `title` from `/markets` (the question text) |
| `fedwatch_outcome` | Bucket `fedwatch_prob` refers to. Same action as `outcome`, not a different cumulative target |
| `kalshi_yes_bid/ask/last/mid`, sizes, `kalshi_volume`, `kalshi_volume_24h`, `kalshi_open_interest`, status, close time | Live Kalshi quotes |
| `fedwatch_prob` | Derived probability of `fedwatch_outcome` |
| `diff_mid`, `diff_last` | Kalshi mid (or last) minus `fedwatch_prob` (percentage points in 0–1 units) |
| `fedwatch_missing`, `fedwatch_missing_reason`, `fedwatch_status` | Quality flags |
| `fedwatch_source` | Short source code. `derived_zq` when `fedwatch_status` starts with `derived`; otherwise the status, or `unavailable` |
| `fedwatch_source_detail` | Long source description (Yahoo ZQ + NY Fed EFFR, not an official FedWatch print) |
| `zq_contract`, `zq_price`, `zq_implied_avg_rate`, `zq_quote_ts_utc` | Futures input for that meeting month |
| `current_target_low/high`, `effr`, `effr_effective_date` | NY Fed inputs |
| `fedwatch_expected_25bp_moves`, `fedwatch_s_pre`, `fedwatch_e_post`, `fedwatch_e_source` | Incremental bootstrap (pre-rate S, post-rate E, expected 25 bp steps at that meeting, and whether E came from a no-meeting-month anchor or an inversion) |

Mapping: these Kalshi contracts are about the *action at that meeting*. Hold =
no change at that meeting; Cut/Hike 25bps = a 25 bp move at that meeting;
Cut/Hike >25bps = the 50 bp-or-more tail at that meeting. That is the
incremental FedWatch split, not the cumulative target versus today’s range
(those coincide only for the next meeting).

## Sample size so far

- First snapshot: Sunday 6 Dec 2026 (weekend run; ZQ quotes are Friday 4 Dec
  close). See `data/h18/last_run.json` for the exact counts after that run.
- Open events and markets at that time: 10 FOMC dates × 5 outcomes = 50 rows,
  from Dec 2026 through Jan 2028. The 9 Dec 2026 meeting is the live one.
- That first snapshot is stored on the later column layout. Quote and
  probability values are unchanged. `fedwatch_source` is `derived_zq`,
  `fedwatch_source_detail` holds the original long source string,
  `fedwatch_outcome` equals `outcome`, `outcome_label` is
  `outcome (market_ticker)`, and `kalshi_market_title` is the public Kalshi
  market title.

## Known biases

- **Not official FedWatch.** Same contracts and published method, different
  venue (Yahoo delayed last vs CME official settlement) and an independent
  implementation. Mid-month and late-month meetings can diverge by several
  percentage points.
- **Timing.** Kalshi quotes are taken at the run instant. ZQ prices are the
  last Yahoo print (on weekends, Friday’s close). Official FedWatch EOD is
  published later (8:45 PM ET). News between the futures close and the Kalshi
  snapshot shows up in `diff_*`.
- **Futures vs a decision contract.** ZQ prices the *monthly average* EFFR,
  not the FOMC binary outcome. Term premium and path-averaging are in the
  futures price and not in Kalshi.
- **EFFR lag.** NY Fed publishes EFFR with a one-business-day lag (the first
  run used the 3 Dec print). The method treats the pre-meeting rate as a
  constant equal to that latest EFFR; it does not splice realized daily EFFR
  into the current month.
- **Late-month meetings and anchors.** A meeting near month-end has few post-change days, so inverting E from that contract is noisy. The logger prefers the next no-meeting month as an anchor and will leave FedWatch missing rather than publish an unstable inversion.
- **Kalshi microstructure.** 1¢ ticks, sometimes one-sided or wide books on
  far-dated meetings; mid can sit far from a tradeable price. Last can be
  stale. Event mids need not sum to 1.
- **Yahoo `ZQ=F` is unsafe.** The continuous symbol did not reliably point at
  the front December contract (it printed the February price). The logger
  only uses dated `ZQ{M}{YY}.CBT` symbols.
- **Tail convention.** Kalshi “>25bps” is the entire 50 bp+ tail, not a
  single 50 bp contract.
