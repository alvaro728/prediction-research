# Market data collection and storage

## Design

Run one Python collector on one host. Capture feeds into an append-only raw journal, validate and normalize sealed batches, publish immutable Parquet with a versioned manifest, and query or replay named versions through DuckDB. Keep discovery market-wide and inexpensive. Limit continuous recording to a research watchlist. The first end-to-end proof is one Kalshi market, from raw capture and restart recovery through reproducible replay. BTC 15-minute markets are an engineering test universe. Research priorities determine which markets to add afterward.

| Tier | Collection plan |
|---|---|
| Daily discovery | Reuse the existing Kalshi scanner for catalog, rules, quoted prices and sizes, volume, open interest, and venue liquidity fields. Record each page's collection time and completeness. A multi-page scan spans a time interval. |
| Continuous watchlist | Capture book snapshots and deltas and public trades for selected markets. Derive best bids and asks from valid reconstructed books. Keep venue ticker quotes, reported volume, liquidity and open interest as separate observations, initially sampled once per minute. Preserve units, measurement horizon, and any cumulative semantics. |
| Reference and settlement | Version market terms when seen or changed. Poll closed markets for final result and any expected benchmark value. Keep pending, void, revised, and missing outcomes distinct. Use the separate market and trade archival cutoffs to backfill historical records. Trade history gives no reconstruction of missing depth. |
| Underlying and external | Prefer the official benchmark when the feed is available. Store exchange quotes and other proxies with separate identities. Add one external feed at a time for a registered study, with issuance, validity, and revision timing where supported. |

[Kalshi book feed](https://docs.kalshi.com/websockets/orderbook-updates) · [Public trades](https://docs.kalshi.com/websockets/public-trades) · [Market ticker](https://docs.kalshi.com/websockets/market-ticker) · [Historical endpoints and cutoffs](https://docs.kalshi.com/getting_started/historical_data) · [CF Benchmarks feed](https://docs.kalshi.com/websockets/cfbenchmarks-value)

### Storage roles and trade-offs

- **Raw JSONL** is the capture and forensic layer. Reuse the E1 recorder and its gap and quarantine records. The continuous design uses one append writer and rolls segments after 15 minutes or 64 MB. Flush at a bounded interval, checkpoint the durable offset, and compress sealed segments. Detect backlog or disk failure, mark the affected interval, and invalidate books until capture and snapshots recover.
- **Parquet** is the analytical archive. Reuse the existing Polars writer and Polymarket partitioning patterns. Partition large tables by dataset, venue or provider, and UTC source date, with an explicit receipt-date fallback. Use coarser partitions for sparse sources. Sort market data by instrument and time and batch writes to avoid tiny files. Derived BBO or bars carry the source and validity of their inputs.
- **DuckDB** queries published files from independent research processes. Its Parquet reader can push filters and projections into scans. Publish manifests before readers discover a version. DuckDB is embedded and needs no shared writable database for this design. Keep **SQLite** for small transactional state such as cursors, archive jobs, and later paper accounting. Keep daily scanner gzip CSV for discovery and interchange. The dashboard SQLite scaffold is outside capture and research storage. [DuckDB Parquet support](https://duckdb.org/docs/stable/data/parquet/overview) · [DuckDB concurrency](https://duckdb.org/docs/stable/connect/concurrency.html)
- **Manifest publication** uses staging, validation, checksums, and an atomic local rename of the complete version directory. Readers use the named manifest and its file list. Late data and compaction publish a new version. The first exporter operates on sealed, bounded batches in memory. Segment streaming, remote publication, and operational checkpointing belong to later collection work.

## Shared observation schema

All observations carry source and local timing independently. Store UTC time as signed Unix nanoseconds. Preserve precision supplied by the source. A null source timestamp with a quality flag is valid when a feed omits it.

| Field group | Contract |
|---|---|
| Identity | Stable observation ID and raw record link. Track the provider, dataset, venue, native instrument and event IDs, and namespaced internal instrument ID. Future adapters can add reviewed cross-source entity mappings. |
| Source time | Source timestamp and what it denotes, such as an exchange event, last trade, release, or finalization. Publication time is separate when the feed supplies it. |
| Local time | Receipt, planned poll time if relevant, deterministic ingest ordinal, and actual time available to a live consumer when measured. Archive import receipt does not stand in for historical arrival. An unmeasured availability field stays null. |
| Sequence | Capture run, connection, subscription, source sequence and clock where supplied. Compare sequence within its documented feed scope. |
| Provenance | Source file and line, raw payload or reference, schema and adapter revision, and quality flags. Distinguish observed values, proxies, and official benchmarks. |

Use typed data for instrument versions and rules, trades, book events, quotes, market metrics, settlements, external observations, and coverage. Keep native instrument identifiers and reviewed equivalence mappings. Similar titles do not establish identical payoffs. For rule history, preserve when a rule applied and when it was observed separately wherever both are available. Use exact decimals or encoded integer units for prices, quantities, and payouts. Larger on-chain integers must retain their lossless representation. For signed deltas, preserve the venue's level-change semantics.

### Implemented in E1 export v1

| Parquet file | Contents |
|---|---|
| `raw_records` | Every physical JSONL line as exact bytes, its file checksum and line number, record kind, and disposition. Includes malformed, blank, duplicate, and unsupported rows. |
| `observations` | The common envelope. Fan out each recorded spot line into Coinbase, Kraken, and combined proxy observations with individual receipt and source timestamps when present. Collector lifecycle and gap events keep recorder provenance. Availability and sequence columns remain null in REST data where unobserved. |
| `instrument_versions` | Captured market status, event, rules, benchmark ID, timing, strike, price grid, volume, and open interest. Rule text and full market payload remain linked to the original record. |
| `book_events` | Captured REST snapshots with a typed list of outcome, side, exact price, and quantity. An empty successful snapshot has an empty list. Compute the implied YES ask from the NO bid for the Kalshi binary contract in the sample SQL. |
| `settlements` | Pending and final observations, errors or incompleteness when recorded, official outcome and reported benchmark value, finalization time, and deadline status. |
| `external_observations` | Captured spot mids and combined proxy values with decimal prices and bid/ask where the raw quote supplies them. Stored values preserve exact digits present in E1. The exporter does not recalculate the original recorder's floating-point midpoint. |

The exporter accepts sealed `.jsonl` and `.jsonl.gz` files or a directory of them. It preserves the decoded JSONL bytes for compressed inputs and records the original compressed file checksum. Original files remain untouched. Duplicate detection is deliberately conservative. Accepted lines with the same bytes apart from surrounding whitespace normalize once. Every physical copy survives in `raw_records`, and differing payloads survive as distinct observations. E1 coverage counts distinct scheduled slots received before close. A sample received at least one second after its scheduled poll gets a `late_sample` flag. Regressions in receipt order are also flagged without rewriting timestamps.

Precision outside `DECIMAL(38,18)` is archived in raw and flagged invalid for normalization. The manifest includes input checksums, decoded checksums, line counts, decoder fingerprints, the Polars version, table checksums, byte and row counts, dispositions, and window coverage. Same input names, bytes, and writer versions reproduce the same version. A re-export verifies the existing file checksums and refuses to overwrite an inconsistent version.

## Recovery, coverage, and point-in-time replay

1. **Sequence gaps:** validate the Kalshi subscription sequence before applying updates. On a gap, mark affected books invalid and recover with replacement snapshots. Start a new epoch on reconnect. Expose gap bounds, resync time, and stale intervals. A later REST snapshot or trade pull can add observations while the original missing interval remains recorded.
2. **Identity and revisions:** link live and historical trades by venue and native trade ID when available. For book messages use feed-scoped connection, subscription, sequence, and message position where needed. Matching price and size are insufficient for deduplication. Keep corrections and blockchain reorganizations as new records with supersession links.
3. **Schema drift:** use compatible nullable additions. Version semantic, unit, and identity changes and convert them explicitly. Quarantine parse failures with raw bytes and context. Measure coverage by instrument and time window, detect unknown shapes, and alert on freshness, sequence gaps, restart loss, or sustained queue pressure.
4. **Reproducibility:** pin manifests, capture coverage, code and config versions, source revisions, and rule versions. Replay live captures in availability order using the ingest ordinal as a tie-break. Use recorded release vintages and conservative, documented clock assumptions for historical imports. Exclude data from execution claims when timing or depth is inadequate. Keep settlement labels out of strategy inputs until available.

## Adding providers

Add a source adapter to the common envelope and a typed payload table only when needed for a registered study. Keep provider licensing, archive revisions, and coverage in manifests.

| Source | Identity and timing that the adapter must preserve |
|---|---|
| Polymarket official APIs | Event and condition IDs, outcome token IDs, trade identities, provider-specific book sequencing and refresh rules, and separate mappings for reviewed cross-venue contracts. |
| External exchange and futures feeds | Native symbol or contract ID, quote units, multiplier, tick grid, expiry, and session calendar. Record individual maturities and version derived roll rules. |
| Blockchain | Chain ID, block number and hash, transaction and log position, exact token units, confirmation state, and observed reorgs. Track observation and finality eligibility separately. |
| Economics | Series, reference period, first publication, revisions and vintage. Consensus estimates are separately attributed inputs. |
| Weather | Station or grid, model, run issue time, forecast validity, and observation. Keep station history and exact settlement-rule mapping. |
| Shipping and aviation | Provider-scoped vessel, aircraft, flight or voyage, port or airport IDs. Distinguish scheduled, estimated and actual events and preserve provider gaps. Use aggregated indicators where adequate. |

## Measured storage and archival policy

The verified E1 run measured **1,120,900 bytes of raw JSONL** and **251,619 bytes across six Parquet files**, including **142,880 bytes for the lossless raw table**. The remaining five typed files totaled **108,739 bytes**. These measurements cover the REST capture. WebSocket throughput and compression still need a live measurement. The committed wide daily scanner snapshot is about 5.4 MB compressed.

For planning only, 200–420 compressed bytes per incoming message across raw and typed files implies these volumes for one archive copy:

| Aggregate rate | Growth per day | 30 days |
|---:|---:|---:|
| 25 messages/sec | 0.43–0.91 GB | 13–27 GB |
| 100 messages/sec | 1.73–3.63 GB | 52–109 GB |
| 500 messages/sec | 8.64–18.14 GB | 259–544 GB |

The first exporter has **no raw expiration or deletion policy**. Preserve original files and pin any raw and normalized artifacts used in a registered experiment. Before choosing retention windows, measure at least one busy week by feed. Record bytes per event, sustained and burst rates, current disk footprint, export staging headroom, backup/restore time, and storage and request charges. Project each proposed watchlist and retention duration with an off-host copy. Review the numbers against the roadmap budget and data licenses. Prefer compressing sealed raw data and moving verified copies to cheaper storage. Any future deletion or expiration rule needs separate approval, a tested restore, and a check against pinned manifests. [Example object-storage pricing](https://developers.cloudflare.com/r2/pricing/)

## Clock synchronization for cloud deployment

- Run one NTP client such as `chronyd` using the cloud provider's recommended time source. Start the collector after synchronization. Check `chronyc tracking` for the reference, system offset, root dispersion, and leap status, and retain offset measurements with run diagnostics.
- As a starting operating target for one-second capture, flag unsynchronized status or offsets above **50 ms** and keep those intervals out of latency-sensitive research until checked. Tighter strategies need a measured clock-error budget. Record paused or stepped clocks and capture a new anchor after resume. Prefer gradual adjustments during normal collection.
- Timestamp receipt as close to socket arrival or HTTP completion as the adapter allows. Use UTC for alignment, monotonic time for durations, and sequence or ingest order for ordering evidence. Clock synchronization cannot recover an upstream event timestamp that the feed omitted.

[Ubuntu chrony client and tracking documentation](https://ubuntu.com/server/docs/how-to/networking/chrony-client/)

## Verify locally

From the repository root. Use an existing sealed E1 file in place of the example path when needed.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q

CAPTURE=/tmp/kalshi-e1-verify.TXO9is/2026-12-06.rest.jsonl
OUT="$(mktemp -d /tmp/kalshi-parquet.XXXXXX)"
DATASET="$(python -m marketdata.export_e1 "$CAPTURE" --out "$OUT")"
python -m marketdata.export_e1 "$CAPTURE" --out "$OUT"
python - "$DATASET" "$CAPTURE" <<'PY'
from pathlib import Path
import hashlib
import json
import sys

import duckdb

dataset, capture = map(Path, sys.argv[1:])
manifest = json.loads((dataset / "manifest.json").read_text())
with duckdb.connect() as db:
    for name, spec in manifest["tables"].items():
        path = dataset / spec["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == spec["sha256"]
        db.read_parquet(str(path)).create_view(name)
        assert db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] == spec["rows"]
    restored = db.execute("SELECT raw_bytes FROM raw_records ORDER BY line_number").fetchall()
    assert b"".join(raw for (raw,) in restored) == capture.read_bytes()
    for query in db.extract_statements(Path("docs/e1-parquet.sql").read_text()):
        print(db.execute(query).fetchall())
PY
```

The genuine E1 capture reconciled **1,040** input lines byte-for-byte, **120 of 120** successful book slots with **1,665** exact bid levels, and **2,736** spot and proxy observations. DuckDB returned a finalized **NO** outcome and official BRTI value **46,627.68**. Coinbase supplied a source timestamp for each of its 120 final-window observations. Kraken and the combined proxy had receipt timestamps but no source timestamp in that window. Trades and book deltas are outside this capture and have no implemented typed export here.

## Implementation order

1. **Bounded REST export.** Validate the existing E1 capture, schema, manifests, and DuckDB reconciliation. Keep this step independent of deployment and venue credentials.
2. **Sequence-safe Kalshi capture.** Reuse the existing signer, WebSocket client, and book primitives. Implement a subscription-scoped state machine against fixture messages. Test duplicates, missing sequence, replacement snapshots, reconnect, and rollover. Capture one authorized market-data-only stream with trades and prove deterministic book replay before using it for execution research.
3. **Continuous collection and backfill.** With deployment approval, run the read-only recorder and bounded exporter on one Linux VM under systemd. Set time-sync, disk, queue, and file-age alarms. Verify restart, sealed-file transfer, and off-host restore. Deploy REST first if useful and switch the depth feed after the sequence-safe collector passes. Keep daily discovery and historical trade backfills running independently.
4. **Expand by evidence.** Benchmark a busy week, choose additional watchlists from research needs, and add one external input with a point-in-time join test. Scale file retention or throughput when measurements justify it.

The current change provisions no infrastructure, introduces no external adapters, and has no live trading path.
