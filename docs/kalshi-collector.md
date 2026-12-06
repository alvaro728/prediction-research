# Read-only Kalshi collector

The collector discovers Kalshi markets from explicit series filters or ticker selections. It archives market metadata and settlement rules, public trades, YES and NO bid ladders, derived top of book, and official settlement. One Python process owns the SQLite journal and publishes immutable JSONL segments and manifest-backed Parquet. It has no trading endpoints, private account subscriptions, or order execution paths.

## Run locally

Use Python 3.12. Use a fresh output directory for a new capture. Reuse it to resume the same watchlist and its recorded trade checkpoints. An output directory has one collector writer.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q

OUT="$(mktemp -d /tmp/kalshi-collector.XXXXXX)"
python -m marketdata.kalshi_collect --transport rest --series KXBTC15M \
  --max-markets 1 --duration 45 --out "$OUT"
python -m marketdata.query_capture "$OUT" --sql docs/kalshi-collector.sql
```

Repeat `--series` or `--ticker` for other series and markets. Explicit open tickers take priority within the market cap. Within that policy, the earliest close wins, with ticker as a stable tie-break. A known finalized ticker passed with `--ticker` can verify metadata and settlement without waiting on a live close. Omit `--duration` for continuous operation. Ctrl-C and SIGTERM stop collection, commit the journal, and publish the remaining batch. Finishing an in-flight public request can extend wall time slightly.

### WebSockets

Kalshi requires authentication for the handshake even for public market-data channels. Only provide a key provisioned for market data. The REST client operates anonymously in both modes. The WebSocket client reads the dedicated `KALSHI_MARKET_DATA_KEY_ID` and `KALSHI_MARKET_DATA_PRIVATE_KEY_PATH` variables only when `--transport ws` is selected. Keep the PEM outside the repository. [Kalshi WebSocket quick start](https://docs.kalshi.com/getting_started/quick_start_websockets) · [API keys](https://docs.kalshi.com/getting_started/api_keys)

```bash
export KALSHI_MARKET_DATA_KEY_ID='market-data-key-id'
export KALSHI_MARKET_DATA_PRIVATE_KEY_PATH='/absolute/path/to/market-data.pem'
python -m marketdata.kalshi_collect --transport ws --series KXBTC15M \
  --max-markets 1 --duration 60 --out "$OUT"
```

Only the `orderbook_delta` and `trade` channels are subscribed. Each connection has a distinct persisted epoch. The collector checks sequences per subscription, including interleaved updates for different tickers. A fresh snapshot replaces that market's book. Signed deltas update exact fixed-point quantities, and zero balances remove levels. A gap, inconsistent replay, delta before snapshot, invalid depth, or disconnect closes the session. The next connection starts fresh and waits for its snapshots. A watchlist change also opens a new epoch. Market discovery and settlement polling continue on the independent REST lane. [Kalshi sequencing and book semantics](https://docs.kalshi.com/websockets/orderbook-updates) · [Public trades](https://docs.kalshi.com/websockets/public-trades)

## Integrity and recovery

- **Trades.** Poll timestamp-bounded, paginated public trades in both modes, with overlap for late or cached responses. After a socket failure the next maintenance pass requests reconciliation. Use the separate trade archive cutoff and retain a persistent per-market watermark. Advance it only after the required pages are read, and shrink the time slice on pagination limits. Stable native trade IDs de-duplicate REST, WebSocket and restart copies. Conflicting copies are archived as conflicts for review. Recovery covers the configured initial lookback and subsequent completed intervals. An unresolved page cap is a recorded gap. [Kalshi Get Trades](https://docs.kalshi.com/api-reference/market/get-trades) · [Historical cutoffs](https://docs.kalshi.com/getting_started/historical_data)
- **Books.** Public REST samples books at the configured poll interval, subject to request and maintenance time. There are no incremental or exchange-sequenced books in REST mode. Long intervals between observations, failed polls, and socket gaps are recorded. Fresh WS snapshots restore state after gaps. Missing book history remains missing. A crossed or locked observation has a quality flag. For as-of queries, stop carrying a WS book at its connection's gap or disconnect marker.
- **Time and limits.** Capture local receipt in UTC nanoseconds. Record exchange event time and exchange send time separately when supplied. REST order books can omit exchange time and sequence, which remain null. Quote decisions based on fixture or replay data should honor the clock requirements in [data-architecture.md](data-architecture.md). REST uses a single paced lane with a half-second minimum interval and bounded exponential retries for rate limits and transient failures. Read buffers, page counts, watchlists, and archive batches are bounded. [Kalshi limits](https://docs.kalshi.com/getting_started/rate_limits)
- **Settlements.** The process carries watched markets across restarts and checks expired ones until finalized. Save the venue's result, official underlying value when present, and contractual payout as separate fields. For an explicit old ticker, a live lookup returning 404 falls back to the public historical market endpoint.
- **Publication.** The journal transaction couples trade identities and recovery cursors to captured records. Sealing commits a fixed range before publishing it. The raw JSONL and manifest-backed Parquet are synced before the published checkpoint advances. A restart after publication and before that checkpoint republishes the same range. Read the catalog via the query command so incomplete or orphaned exports stay out of research. SQLite, raw segments and Parquet are retained locally. No archival expiration or automatic deletion is enabled.

## Query the capture

The included [DuckDB SQL](kalshi-collector.sql) shows capture counts and timestamp presence, sampled BBO, distinct trade IDs, and final outcomes. For further queries, use the committed publication catalog through Python:

```bash
python - "$OUT" <<'PY'
from pathlib import Path
import sys
from marketdata.query_capture import open_capture

with open_capture(Path(sys.argv[1])) as db:
    print(db.execute("""
        SELECT o.instrument_id, count(*) AS trades, min(o.source_ts_ns) AS first_trade
        FROM trades t JOIN observations o USING (observation_id)
        GROUP BY o.instrument_id
    """).fetchall())
PY
```

The query interface exposes the raw record, observation envelope, instrument version, trade, book event, settlement, and E1 external observation tables. A delta's nested quantity is the signed change, while `size_after` is the reconstructed quantity at that level. Book snapshots contain the replacement level list.

## Verification boundary

Local automated tests exercise documented WebSocket frames, exact bid arithmetic, interleaved per-subscription sequences, duplicate frames, negative depth, snapshot replacement, reconnect with a fresh epoch, and archived delta queries. REST fixtures exercise selection, pagination failure, historical trade recovery, duplicate trades, and settlement. Restart fixtures verify replaying a sealed, published segment after a checkpoint interruption.

Live local verification used public REST. Authenticated WebSocket handshake, venue subscription behavior, and live WebSocket recovery require a separately configured market-data key. The collector has not been deployed continuously.
