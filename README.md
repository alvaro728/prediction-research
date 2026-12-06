# Prediction Research Inc: research workspace

Working repo for the month-one plan (3 December 2026). Month one runs on Kalshi only and tests five hypotheses with public market data and paper results: H1 (final minute of 15-minute crypto markets), H2 and H3 (longshot calibration and maker returns), H4 and H5 (sum-to-one and nested-threshold violations). H6 to H8 wait for month two.

Ground rules from the plan, enforced in code: nothing here holds a key that can place orders (the client has no order methods), paper results before money, quarter Kelly at most.

## Layout

| Folder | What it holds | Workstream |
|---|---|---|
| `prlib/` | Read-only Kalshi client, request signing, fee maths, order-book helpers, bulk data pulls | shared |
| `mechanics/` | Mechanics note (fees, rounding, order types, settlement rules) and `fee_table.py` | 2 |
| `recorder/` | H1 recorder for the last two minutes of each 15-minute window, fair-value model, analysis with the kill rule | 7 (H1) |
| `scanner/` | H4/H5 scanner over every open Kalshi market, snapshot and watch modes | 7 (H4, H5) |
| `h18/` | Daily KXFEDDECISION book snapshot and CME FedWatch probabilities | H18 |
| `notebooks/` | H1 trade pre-test, H2/H3 calibration, H1 recorder analysis; figures in `notebooks/figures/` | H1, H2, H3 |
| `papers/` | One notes file per paper, five-line template | 5 |
| `research/` | Hypothesis database (`hypotheses.csv`), 40-row market survey (`market_survey.csv`), data inventory (`data_sources.md`), hypothesis audit (`hypothesis_audit.md`), market discovery (`market_discovery.md`) | 3, 4, 6 |
| `data/` | Small committed samples only; raw data stays local (see `.gitignore`) | |
| `tests/` | Fee table, book maths, H1 model, scanner checks | |

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q
```

Everything except the WebSocket recorder works with no account. Kalshi serves market data, order books and trades publicly; the WebSocket API needs a key even for public channels ([Kalshi WebSocket quick start](https://docs.kalshi.com/getting_started/quick_start_websockets)).

### API key (only for `--mode ws` and faster rate limits)

1. In Kalshi, create an API key. Keep the private key file outside the repo.
2. Export it:

```bash
export KALSHI_KEY_ID="your-key-id"
export KALSHI_PRIVATE_KEY_PATH="$HOME/.kalshi/kalshi.pem"
```

`prlib/auth.py` signs requests when both are set. The client code has no order endpoints, but a Kalshi key itself can trade, so keep it on the recorder machine only and never paste it into an AI tool (plan ground rule 1). `*.pem`, `*.key` and `.env` are git-ignored.

## How to run each tool

### Fees (`mechanics/`)

```bash
python3 -m mechanics.fee_table           # plan's 95/97/98c table, cent and direct-member rounding
```

### General Kalshi market data collector

See the [read-only collector runbook](docs/kalshi-collector.md) for configurable discovery, REST and WebSocket capture, restart recovery, and DuckDB queries.

### H1 recorder

See the [E1 recorder runbook](docs/recorder-e1.md) for a bounded BTC capture and its coverage and settlement report.

```bash
# public REST mode: books every second from T-120s, Coinbase + Kraken spot as an index proxy
python3 -m recorder.record_15m --coins BTC,ETH,SOL --out data/raw/h1

# key mode: order-book deltas plus Kalshi's own CF Benchmarks feed, including the running 60s average
python3 -m recorder.record_15m --mode ws --coins BTC,ETH,SOL,XRP,DOGE --5hz --out data/raw/h1

# analysis and kill-rule verdict
python3 -m recorder.analyze data/raw/h1
```

The kill rule needs 500+ windows, which is about five days of one coin or under two days of three coins. Run the recorder on an always-on machine (a small VPS or a spare laptop) under `tmux` or `systemd`, not on a laptop that sleeps. Use `--mode ws` once the key exists: REST mode only approximates the index from exchange prices, and the analysis reports how far that proxy missed the settlement value.

### H4/H5 scanner

```bash
python3 -m scanner.scan snapshot --out data       # one full pass: snapshot + flags
python3 -m scanner.scan watch --every 300 --out data   # repeat; follows each flag to time how long it lasts
```

Snapshots land in `data/snapshots/<date>/` and flags in `data/flags/<date>.jsonl`. Flags are split into riskless (H4A all-NO, H5 nested ladders) and conditional (H4B all-YES, which only holds if the outcome set is truly exhaustive; check the rules before counting one). A GitHub Action (`.github/workflows/daily-scan.yml`) runs one pass a day and keeps the output as a build artifact.

### H18 Fed decision logger

```bash
python3 -m h18.log --out data
```

One pass records every open `KXFEDDECISION` market: the quoted prices and the full YES and NO bid ladders from the public order book. Files land in `data/h18/<date>/snapshot_<HHMMSS>.json` with `schema_version` 1 and stay out of git, same as the scanner. `.github/workflows/daily-h18.yml` runs at 14:30 UTC, with the H4/H5 scan, and uploads the file as an artifact kept 90 days. The logger does not sign Kalshi requests and has no order path.

The file's `comparison` block is the kill-rule check, and it runs only when FedWatch probabilities are present. It covers the next meeting only. FedWatch publishes the probability of each target-rate level at a meeting, and the Kalshi contract pays the change at that meeting, so those match only when today's target range is the rate going in. Later meetings are stored and not forced into a gap. The hurdle is the maker fee per contract (100-contract cent rounding in `prlib/fees.py`) plus half the spread. A second flag adds the taker fee. The current target, used for that crosswalk, is the public FRED series `DFEDTARU` and `DFEDTARL`.

CME does not publish those probabilities without an entitled account. On 6 December 2026 an unauthenticated GET of `https://markets.api.cmegroup.com/fedwatch/v1/forecasts` returned 401. The [FedWatch End-of-Day API](https://www.cmegroup.com/market-data/market-data-api/fedwatch-api.html) is a paid product (listed at $25/month) and uses OAuth ([endpoint reference](https://cmegroupclientsite.atlassian.net/wiki/spaces/EPICSANDBOX/pages/457320466/CME+FedWatch+End-of-Day+API), [token endpoint](https://cmegroupclientsite.atlassian.net/wiki/display/EPICSANDBOX/Client+API+Service+Adoption+using+OAuth+2.0+Protocol)). Until `CME_FEDWATCH_CLIENT_ID` and `CME_FEDWATCH_CLIENT_SECRET` are set, or a short-lived `CME_FEDWATCH_ACCESS_TOKEN`, the job still writes the Kalshi snapshot and sets `fedwatch.available` to false. The [Atlanta Fed Market Probability Tracker](https://www.atlantafed.org/research-and-data/data/market-probability-tracker) is a different object, an options-implied distribution for three-month SOFR, and is not used in its place. The public FedWatch tool page is not an unauthenticated data API.

### Bulk pulls for the notebooks

```bash
# H1 pre-test: every BTC 15-minute market for 5 days, then all trades in each market's last 60s
python3 -m prlib.pull settled --series KXBTC15M --days 5 --out data/h1/btc15m_markets.csv.gz
python3 -m prlib.pull trades --markets data/h1/btc15m_markets.csv.gz --last-seconds 60 --out data/h1/btc15m_trades_last60.csv.gz

# H2/H3: up to 3 settled markets per series over 7 days, then their trades
python3 -m prlib.pull settled --days 7 --max-per-series 3 --max-markets 1500 --max-scan 600000 --out data/h2/markets.csv.gz
python3 -m prlib.pull trades --markets data/h2/markets.csv.gz --max-trades 2000 --out data/h2/trades.csv.gz
```

`prlib.pull` switches to Kalshi's historical endpoints automatically for anything settled before the live/historical cutoff ([historical data docs](https://docs.kalshi.com/getting_started/historical_data)).

### Notebooks

```bash
cd notebooks && jupyter execute --inplace H1_trades_pretest.ipynb H2_H3_calibration.ipynb H1_recorder_analysis.ipynb
```

## Dashboard

Plain-English guide to every panel: `docs/dashboard-guide.md`.

`dashboard/` is a static React snapshot of the month-one numbers: gates, hypotheses, H1 final-minute results and recorder, H2/H3 calibration, the H4/H5 scanner, fees and paper status. It reads `dashboard/client/src/data/snapshot.json`, which `export_data.py` builds from the files in `data/` and `research/`. It is a snapshot rather than a live feed because Kalshi's API rejects browser requests from other sites.

Refresh after new pulls or recorder runs:

```bash
python3 dashboard/export_data.py
cd dashboard && npm ci && npm run build   # output in dashboard/dist/public
```

## Where things stand

See the [approved roadmap](docs/roadmap.md) for the research, engineering, and validation sequence. The [market data architecture](docs/data-architecture.md) includes the E1 Parquet export and DuckDB verification commands.

Start with `docs/project-status.md` for the handoff summary and open items, and `docs/polymarket-plan.md` for the next data work. See `research/hypotheses.csv` for the live status of every hypothesis, and `mechanics/README.md` for the fee findings. First results are in the executed notebooks; all are smoke-test sizes, not the samples the kill rules need.

First numbers (3 December 2026, all calculated here from Kalshi's public API):

- **Fees.** The 15-minute crypto series carry `fee_type: quadratic`, multiplier 1: standard taker fee, no maker fee. The plan's 95/97/98c table reproduces exactly with whole-cent rounding.
- **H1 pre-test.** Over 472 BTC windows (28 Nov to 3 Dec), takers who bought the leading side at 90c+ in the final minute lost 0.59c per contract after fees (95% CI -1.74 to +0.35). Buys in the last 10 seconds made +0.71c, but only 37 windows had them.
- **H2.** On a 1,245-market smoke sample, YES contracts under 10c traded at 3.26c and settled YES 1.29% of the time: a 1.97c gap against 0.22c of NO-side fee plus about 2c of half-spread. Inside costs on this sample.
- **H3.** Makers on the NO side of YES longshots earned +2.05c per contract before adverse selection.
- **H4/H5.** The first full pass (166,345 markets) found two riskless flags, both worth $0 at top of book.

| Gate | Date | What has to exist |
|---|---|---|
| Gate 1 | 20 December | Mechanics note, survey, data inventory, literature notes, hypothesis database, recorder running |
| Gate 2 | 3 January | H1 to H5 each tested against its kill rule, with a keep or kill decision |

## Conventions

- Prices are in dollars (0.97, not 97). Fees use the schedule formula and round up; `prlib/fees.py` supports cent and direct-member rounding.
- Every number in a notes file or notebook cites where it came from, or says it was calculated here.
- Raw data never goes in git. Commit only samples small enough to rerun a notebook.
