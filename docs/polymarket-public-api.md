# Polymarket public market-data proof of concept

This is an anonymous research capture for Polymarket's international venue. It records a bounded sample of official responses in Parquet for DuckDB. It has no authenticated client or trading interface. The [Polymarket Institute data guide](https://institute.polymarket.com/data) explains the API families. The [Data API v2 reference](https://docs.polymarket.com/api-reference/data-api/overview) governs v2 paths, cursor semantics and retention. In a live probe, the legacy Data API `/ok` returned HTTP 410 with a retirement message, while `/v2/status` returned HTTP 200.

## API coverage

| Research input | Source and capture scope | Interpretation |
| --- | --- | --- |
| Market metadata, rules and categories | Gamma keyset discovery, one optional selected slug, one closed slug and the selected market's tags | Capture the rule description, source, outcome labels, token ordering, reported volume and liquidity. Tags can be overlapping and change over time. A backfill of today's descriptions cannot establish historical rule versions. |
| Historical trades | Data API v2 `/trades` by open and closed condition, taker side | The market/event filter serves a fixed three-year window. The global feed covers the current and previous calendar months. Start and end filters apply to the wallet shape. The documented default minimum amount is 0.01 even when the filter is set to zero. Transaction hash can recur across fills. |
| Historical prices | Data API v2 `/prices-history`, selected outcome token, 30-minute recent sample and two resolutions for a 48-hour historical window | Chart points are bucketed prices, with a possible terminal point. Fine points have limited retention. Preserve and flag points outside the requested window. |
| Wallet activity and positions | Data API v2 `/activity` and `/positions`, for a public address from the trade sample or `--wallet` | Position rows are snapshots at retrieval. `last_event_at` records related activity and cannot date the whole snapshot. The official day-end snapshot endpoint is outside this sample. |
| Book and liquidity | CLOB REST `/book`, then public market WebSocket for the same selected token | Snapshot depth and best prices are queryable. WebSocket level updates preserve the reported size and best quotes. A zero size removes a price level. The feed exposes timestamps and hashes but does not expose a sequence number. |
| Fees | CLOB REST `/fee-rate` and `/clob-markets/{condition_id}` | Captures both the token-level base fee field and the market's fee curve. These are current parameters. Historical fee research still needs a dated fee schedule or fee evidence from fills. |
| Final resolution | Data API v2 `/resolutions` for the closed condition | Store official lifecycle state, the raw oracle value and payout vectors when present. Compare vector length to the number of outcome tokens and flag missing or negative entries. Preserve incomplete records. Use only matched, terminal, validated payout vectors as candidate labels after checking the provider’s encoding and market rules. Gamma prices never supply missing payouts. |

[Gamma market discovery](https://docs.polymarket.com/api-reference/markets/list-markets-keyset-pagination) · [Market tags](https://docs.polymarket.com/api-reference/markets/get-market-tags-by-id) · [Trades](https://docs.polymarket.com/api-reference/feeds/list-trades) · [Price history](https://docs.polymarket.com/api-reference/markets/get-a-tokens-price-history) · [Wallet activity](https://docs.polymarket.com/api-reference/feeds/list-account-activity) · [Positions](https://docs.polymarket.com/api-reference/wallet/list-positions-for-a-user-or-market) · [Order book](https://docs.polymarket.com/api-reference/market-data/get-order-book) · [WebSocket market channel](https://docs.polymarket.com/api-reference/wss/market) · [CLOB fee and market details](https://docs.polymarket.com/api-reference/markets/get-clob-market-info) · [Resolution state](https://docs.polymarket.com/api-reference/markets/get-resolution-state)

Discovery samples open markets reporting liquidity of at least 10,000 in Gamma and selects the first eligible one. Use `--slug` for a reproducible target. Gamma uses `after_cursor`, while v2 feeds use the opaque `cursor`. The manifest distinguishes a terminal page from a page budget, a broken cursor and a request failure. It reports normalized counts and source time bounds separately from returned rows. A feed that reached its terminal cursor is complete for its API scope. The run cannot certify venue-wide completeness.

REST requests are serial and start at least 300 ms apart with a hard cap of 40 attempts and 512 KiB per response. The sample uses at most three pages of ten rows per paginated query. A 429 can cause one retry after the reported delay. If the wait exceeds five seconds, remaining requests to that host stop for the run. Failed or truncated responses are retained with their status or error. WebSocket capture is capped at 20 subscription seconds, 24 frames and 2 MiB. Polymarket documents limits of 800 v2 requests per 10 seconds in aggregate, 300 for trades, and 200 each for activity, positions and price history. These are published limits. The live tests probed normal use and the unit tests simulated 429 responses. [Official rate limits](https://docs.polymarket.com/api-reference/rate-limits)

## Storage and timestamps

Each run writes a fresh directory with Zstandard-compressed Parquet, raw response bodies and WebSocket message bytes, plus `manifest.json` with file SHA-256 hashes, row counts, sampling and error details, Git HEAD and hashes of the capture source files. Keep the manifest with the Parquet files. No existing output is replaced. The output contains public wallet addresses and full API payloads, so keep captures local and outside Git.

The shared observation columns join to venue-specific tables on `observation_id` and to the raw response on `raw_id`. Condition ID is the instrument key and token ID identifies an outcome. Both are strings. `raw_row_index` is zero-based within an array, the `data` or `markets` list, or the decoded WebSocket batch. It is zero for a single object. `raw_child_index` points to the entry inside `price_changes`. Prices, quantities and fees use `DECIMAL(38,18)`; the original oracle integer string remains unscaled. A row that fails parsing remains in the raw response with a manifest issue.

Source and receipt timestamps are UTC Unix nanoseconds. REST durations use a monotonic clock. `source_ts_kind` distinguishes chart, trade, market metadata and book times. Receipt time measures when this client read a response or frame. `available_at_ns` stays null, matching the Kalshi exporter, because the proof of concept does not measure when a replay or live consumer can use the observation. Downloading historical rows today does not establish when they first became available. Null source timestamps and apparent source times after receipt remain visible. Use a synchronized host clock for any latency study. [Shared storage and clock design](data-architecture.md)

Book updates are stored in arrival order. A snapshot and subsequent level changes support exploratory reconstruction during the captured interval. The capture does not verify hashes, prove gap-free continuity, recover missed updates, reconnect or periodically reconcile with REST. Book records from the WebSocket are flagged `unsequenced_book`. A healthy heartbeat only establishes transport liveness. Future continuous capture must separately monitor subscription startup, book observation age and reconciliation age.

The shared envelope can be read across venues with DuckDB `UNION ALL BY NAME`. Venue-specific book and resolution payloads need separate projections. Kalshi books contain two outcome bid ladders and signed deltas. Polymarket books contain both sides for one outcome token and absolute sizes. The bounded Polymarket run stages immutable Parquet directly. It has no durable append journal or cross-run cursor checkpoint. Reuse the Kalshi journal and publication controls when implementing continuous collection.

## Run and query

From the feature worktree with the project environment active, run the following. Choose a new output directory for each capture.

```bash
python -m pip install -r requirements.txt
python -m pytest -q
python -m polymarket.public_api --out /tmp/polymarket-check --ws-seconds 15
```

`--slug` selects an open market. `--closed-slug` and `--history-end` select the settled example and its exclusive chart window end. The default closed market is the 2024 Trump election contract, and its historical request covers Nov 5–7 UTC. `--ws-seconds 0` omits the WebSocket check. A run can preserve partial results and return success if any observations were captured, so check the manifest issues and per-sample stop reasons.

```bash
python - /tmp/polymarket-check <<'PY'
import hashlib
import json
from pathlib import Path
import sys
import duckdb

root = Path(sys.argv[1])
manifest = json.loads((root / "manifest.json").read_text())
with duckdb.connect() as db:
    for name, entry in manifest["tables"].items():
        path = root / name
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]
        relation = db.read_parquet(str(path))
        assert relation.count("*").fetchone()[0] == entry["rows"]
        relation.create_view(path.stem)
    print(manifest["http_status_counts"], manifest["issues"])
    print(db.sql("""
        SELECT sample, count(*) AS n, count(source_ts_ns) AS with_source_time
        FROM observations GROUP BY sample ORDER BY sample
    """).fetchall())
    print(db.sql("""
        SELECT event_type, best_bid, best_ask, len(levels) AS levels
        FROM observations JOIN books USING (observation_id)
        ORDER BY ingest_ordinal LIMIT 12
    """).fetchall())
    print(db.sql("""
        SELECT status, oracle_price_raw, payouts
        FROM resolutions
    """).fetchall())
    assert db.sql("""
        SELECT count(*) FROM observations LEFT JOIN raw USING (raw_id)
        WHERE raw.url IS NULL OR observations.received_at_ns <> raw.received_at_ns
    """).fetchone()[0] == 0
PY
```

## Historical research gates

Wallet acquisition is an API coverage check. The default wallet comes from a recent trade in a currently active market. This selects for recent activity and venue survival, so it cannot define a historical population. Specifying a wallet manually also gives no proof of point-in-time selection. Default-selected samples carry `wallet_selected_from_recent_trade`. Current position rows carry `current_wallet_snapshot` and cannot be historical features. Activity payloads may embed current profile or market metadata. Use verified event fields and separate later metadata from features.

Before a historical study, freeze the universe and wallet selection rule at a training cutoff, using only activity available by that cutoff. Include closed and inactive markets and wallets that later stopped trading. Record date and size filters, feed coverage and missing cohorts. Validate availability and lookbacks on a chronological holdout with an as-of join. Store later outcomes only as labels. The day-end endpoint serves only its published history window, omits dust and carries present-day Gamma metadata. Validate those limitations before treating its historical balances as a research source. [Day-end positions API](https://docs.polymarket.com/api-reference/wallet/snapshot-a-wallets-positions-at-the-end-of-a-day)

For the first acquisition, freeze a small market list spanning two categories and including resolved markets. Start with one UTC week of a pinned trade archive. Compare an overlapping bounded official slice using condition ID and token ID, report matched, unmatched and multiply matched fills, and avoid joining on transaction hash alone. Archive API request filters, cursors, response checksums and coverage. Expand after one coverage review. Use a recorded L2 source only for a specific depth or execution hypothesis.

For the first synchronized capture, run both collectors on one time-synchronized host for a short overlapping window and record clock offsets. Select a small pair set after reviewing payoff terms and settlement benchmarks. Keep Kalshi sequence and restart rules. For Polymarket, open a new connection epoch after disconnect or staleness, require a fresh WebSocket snapshot before deltas, and reconcile periodically with independently captured REST depth and best quotes. Account for HTTP round-trip timing and intervening updates before comparing. Treat persistent differences or stale data as invalid intervals and restart from a fresh snapshot. Reconciliation can expose drift and confirm current observed depth. It cannot reconstruct a missed update. Measure per-venue and simultaneous coverage before using the data in execution research.

## Measured live results

The Dec 6, 2026 run used `--slug xi-jinping-out-before-2027 --ws-seconds 20` with the default page limit and closed market. It lasted 28.4 seconds, used 21 successful HTTP requests, and captured 13 WebSocket frames. Total response and frame payload was 129,495 bytes. DuckDB verified every Parquet file's checksum and row count, joined all 87 observations to their raw records, and reconciled exact trade and chart prices, position sizes, and WebSocket update sizes to the source rows.

| Check | Observed |
| --- | --- |
| Discovery and metadata | Two Gamma pages of five markets each, one explicit market lookup, one closed lookup and five tags on the selected market |
| Trades and wallet | Ten rows each for open-market trades, historical closed-market trades, wallet activity and wallet positions. Each v2 feed advanced through two five-row pages and still advertised another page. The closed-market trades span Nov 6, 2024, 15:20:11–15:20:35 UTC. |
| Price-history retention | Ten recent one-minute points across two pages. The 2024 window returned zero one-minute points and five rows at requested 12-hour resolution, including a terminal point stamped at the requested exclusive end. That last point was preserved and flagged. |
| Order books | One REST snapshot and one WebSocket snapshot, each with 151 levels and best prices of 0.012 bid and 0.013 ask, plus ten WebSocket level updates for the subscribed token |
| Fees and resolution | CLOB returned base fee 1,000 and a fee curve with rate 0.01, exponent 1 and taker-only enabled. For the closed market, the v2 response reported `resolved` and the oracle value string `1000000000000000000`, with no explicit payout vector or `resolved_at`. |
| Timing and errors | Twelve observations lacked a source timestamp, comprising ten position snapshots and two fee responses. Six WebSocket updates carried exchange timestamps about 15–25 ms after local receipt. No HTTP errors or 429s occurred, and this sample cannot establish throughput or latency. |

An earlier run with automatic discovery selected the same market and also received a snapshot and incremental updates. Gamma rejected the exploratory keyset request using `order=liquidity_num` with HTTP 422, so the collector uses the liquidity filter and the API's default order. Unit tests exercise cursor errors, retention boundary handling, exact values, raw provenance and simulated 429 and truncation.

The pre-merge rerun collected 79 observations from 21 successful HTTP responses and a WebSocket sample with one snapshot and two updates. DuckDB read it together with a real Kalshi collector partition and verified that all 23 common columns had identical types. Event IDs were preserved where supplied, and consumer availability was null on both datasets.

## Relationship to the Hugging Face pipeline

`polymarket/hf.py` already selects and downloads day partitions. `polymarket/build.py` and `build_full.py` build the normalized research tables and join market and outcome lookups. These stay useful for fixed historical sample definitions. The new capture reuses the repository's exact-decimal, timestamp and hash helpers and its observation schema. Merging exchange and on-chain records will require a crosswalk for condition, token and transaction identifiers and explicit handling of the grain of each source.

| Existing source | Keep using it for | What the official capture adds |
| --- | --- | --- |
| [`vgregoire/polymarket-users`](https://huggingface.co/datasets/vgregoire/polymarket-users) | Fixed Nov 2022–Mar 2026 corpus with maker/taker fields, event categories, outcomes, historical OHLCV and constructed wallet features. Some historical fee flags are incomplete. | Current official metadata, observable receipt times, wallet activity/position snapshots, fee parameters and prospective book observations. The taker-side sample does not expose paired maker/taker identities. |
| [`krish301/polymarket-crypto-trades-v1`](https://huggingface.co/datasets/krish301/polymarket-crypto-trades-v1) | Raw on-chain `OrderFilled` evidence for selected crypto products in Mar–Apr 2026, including fee and order-hash fields. Reported benchmark fields should be checked per window. | Current venue metadata, lifecycle, chart history, public-wallet queries and forward-looking order book capture. Data API v2 and the exchange smart contract's v2 era are separate version labels. |

For historical spreads, displayed depth, order-flow studies and fill modelling, use a previously recorded historical L2 source for the dates and markets that predate our own recorder. Trade prints and chart points cannot recover submitted or cancelled depth. [Kalshi Eye's Polymarket inventory](https://kalshieye.com/data/polymarket/) is one candidate and lists its archive from Oct 15, 2026. Earlier windows or specialized markets need a source whose dates, token coverage and capture gaps are verified. Vendor coverage was reviewed from published documentation. No historical datasets were downloaded for this proof of concept.
