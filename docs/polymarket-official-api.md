# Polymarket official API sample

Checked 6 December 2026 against the live docs, then against the public endpoints. This is a read-only proof of concept. It does not place orders, and it does not use a key. The US exchange (`docs.polymarket.us`) is a separate API and was not called.

Docs used: [Data API v2](https://docs.polymarket.com/api-reference/data-api/overview), [rate limits](https://docs.polymarket.com/api-reference/rate-limits), [trades](https://docs.polymarket.com/api-reference/feeds/list-trades), [real-time market stream](https://docs.polymarket.com/market-data/realtime-data), and the [Institute data guide](https://institute.polymarket.com/data) (page metadata says 24 July 2026). The Institute page still shows Data API v1 (`/trades?market=`) and Gamma offset examples. The current trade and wallet contract is Data API v2: `https://data-api.polymarket.com/v2`, cursor pagination, `{data, pagination}` envelope, no key.

Run:

```bash
python3 -m polymarket.official_poc --out data/polymarket/official --ws-seconds 6
```

Raw JSONL stays under `data/polymarket/` (git-ignored). Parquet is one version directory with `manifest.json`. Query it with `docs/polymarket-official.sql`.

## What is reusable

The Hugging Face loaders (`polymarket/hf.py`, `build.py`, `build_full.py`, `analyze.py`, `full.py`) stay the source for the Jan-Feb 2026 studies. They already partition parquet by day and never mirror a full dataset. `polymarket/fees.py` is the crypto and sports schedule used for those fills (rate 0.25 exponent 2, and rate 0.0175 exponent 1). It is not a live fee table: Gamma now returns a per-market `feeSchedule`.

The storage contract is the one in `docs/data-architecture.md`: source time and receipt time on every observation, exact decimals, token ids as strings, Parquet plus a manifest, DuckDB as a reader. This sample uses new tables (`observations`, `markets`, `trades`, `prices`, `book_events`, and the wallet and quote tables). It does not import or write the E1 exporter.

`prlib/kalshi.py` is the pattern for a GET-only client: a minimum interval, a bounded retry on 429/503, and no order methods. `PublicClient` follows that and sends `Cache-Control: no-cache`.

## What was missing

Before this branch, nothing in the repo called Gamma, Data API v2, the CLOB, or the market WebSocket. Market text, categories, live books, fees, and wallet positions were not collected. The Hugging Face files stop on 29 March 2026 (`vgregoire/polymarket-users`) and 28 April 2026 (`TimeSeventeen/Polymarket-v1`). Crypto fills (`krish301/polymarket-crypto-trades-v1`) are `OrderFilled` events only.

## Sample

One run at 21:53 UTC on 6 December 2026 made 45 calls and kept 68 observations. Two calls failed: a position snapshot for 2023-01-01 (400) and a Gamma date filter for 21–28 November 2022 (500). Every observation has `received_at_ns`. Trades, prices, books, markets, activity, and the one successful snapshot also have `source_ts_ns`. Quotes, holders, and the tag catalog do not: those payloads have no event time, so the source timestamp is null and the row is flagged `missing_source_ts`.

| Table | Rows |
|---|---:|
| markets | 8 |
| events | 1 |
| tags | 8 |
| trades | 12 |
| prices | 14 |
| positions, including 4 holders and 1 snapshot | 7 |
| activity | 2 |
| book events (1 REST snapshot, 1 websocket snapshot, 5 level updates) | 7 |
| quotes (fee, spread, tick, midpoint, price, open interest, portfolio value) | 7 |
| resolutions | 1 |
| service status | 1 |

The active market used for the book and the wallet walk was "Xi Jinping out before 2027?" (Gamma id 559651). Its event tags were HFC, Geopolitics, World, world affairs, and Earn 3.25%. The `category` field was null. `/tags?limit=8` returned an unrelated page (not a category index). Resolution rules were in the event `description`. `resolutionSource` was empty. `/v2/resolutions` for that open market returned status `posed`, `resolved_at` null, and numeric `price` / `proposed_price` of 69, which is outside 0–1, so it is not a settlement price.

## Coverage

Observed 6 December 2026 unless the cell says the figure is from the docs. Sample sizes are the probes above, not a backfill.

| Endpoint | History we actually saw | Pagination | Rate limit (docs) | Completeness |
|---|---|---|---|---|
| Gamma `/markets`, `/events/{id}`, `/tags` | Catalog row from 2021-01-18 (`startDate` and `createdAt`), with description and a resolution URL. A 2022-11-21 window returned HTTP 500. Windows for 2023-11-01 and 2024-01-02 returned one market each. | Offset and limit. Limit 2, offset 0 then 2: ids 559651–559654, no overlap. Docs: max limit 500. | `/markets` 300 / 10s, `/events` 500 / 10s, `/tags` 200 / 10s. General Gamma 4,000 / 10s. | Full market objects include rules text, outcomes, token ids, fee schedule, liquidity, and quoted bid/ask. `category` was null on this event. Tags live on the event. |
| Data `/v2/trades` | Unfiltered feed: 2 rows, both block time 2026-12-06 21:51:16Z, including when `start` was 2021-01-01. The same two rows and the same `x-trace-id` came back at 21:53 and 21:54, so this shape looks cached; the docs say the bare feed is only the current month plus the previous one. Condition on the 2021-01-18 market: 0 rows. Condition on the 2023-11-01 market: 0 rows. Condition on the 2024-01-02 market: 1 row at 2024-01-31 17:32:55Z, `has_more` true. | Cursor. Page size sticks to the cursor. Page 2 of the bare feed had display offset 2 and `has_more` true. Documented max 1,000. `offset` is not a query parameter. | 300 / 10s, inside 800 / 10s for all `/v2`. | One `proxy_wallet` per row, not maker and taker together. Default `taker_only=true` returned one leg. `taker_only=false` returned two rows, one transaction hash, size 109.64, No at 0.987 and Yes at 0.013. No `winner`. Documented dust floor is 0.01 shares, and `filter_amount=0` means that same floor. Condition and event queries ignore `start`/`end` and use a fixed three-year window. `user` with `start=1` is the documented full-history shape; our 2 newest user rows were still 2026-12-06. |
| Data `/v2/prices-history` | 12-hour buckets, oldest-first, `limit` 2: 2023-10-31 for the November 2023 market and 2024-01-03 for the January 2024 market, both `has_more` true, so the series goes further and we did not page it. The 2025-07 market's first three 12-hour points start 2025-07-04. The 2021 token returned 0 points. `bucket_seconds=60` over the last hour: 5 points from 20:52Z. The same 60-second grid for one hour starting 30 days earlier: 0 points. | Cursor, oldest-first. We stopped at `limit` 2 or 3. | 200 / 10s. | Docs: 12-hour (and 3-hour from July 2026) are permanent, back to 2022-11-18 for the oldest tokens; 1-minute is at least 7 days, 5-minute 60, 30-minute 90. The empty 30-day 1-minute window matches that. A pinned bucket is not silently coarsened. CLOB `/prices-history?interval=1h&fidelity=60` returned 2 points (21:00:26Z and 21:51:16Z), a different grid from Data API v2. |
| Data `/v2/activity`, `/v2/positions`, `/v2/value`, `/v2/holders`, `/v2/oi` | Activity `start=1`, `sort_direction=ASC`, limit 2: that wallet's oldest two rows were trades on 2026-08-26, `has_more` true. This is the wallet's history, not the archive floor. Open positions: 2 rows with `first_entry_at` and `last_event_at`. Holders: 2 per outcome token, no timestamp. Open interest: 4,716,152.42 shares, no timestamp. | Cursor. Holders `limit` is per outcome token. | Activity 200 / 10s, positions 200 / 10s, general 800 / 10s. | Activity types in the schema include TRADE, SPLIT, MERGE, REDEEM. This 2-row page was TRADE only. Profile text is in the payload and is not stored. |
| Data `/v2/positions/snapshot` | 2026-12-05 returned 1 row, `price_source=mark`. 2023-01-01 was rejected: closed UTC days only from 2025-12-31 through 2026-12-05. | Cursor. | Positions bucket, 200 / 10s. | About eleven months, not the trade archive. The source time we store is the next UTC midnight, which is the day cut. |
| Data `/v2/resolutions`, `/v2/status` | One open-market resolution record (see above). Status at 21:53:20Z: serving lag 3 seconds, Polygon chain 137, block 98,592,335. | Resolutions are a list. Status is one object. | Status 100 / 10s. | Status is a freshness watermark, not a market event. |
| CLOB `/book`, `/spread`, `/tick-size`, `/midpoint`, `/price`, `/fee-rate` | Current book only. Snapshot timestamp 21:53Z, 12 bids and 139 asks. Spread 0.001, tick 0.001, midpoint 0.0125, buy price 0.012. Gamma liquidity 332,875.54 and fee schedule rate 0.01, exponent 1, taker only, rebate 0.25 (`politics_fees`). CLOB `base_fee` was 1000. Those two fee numbers were not converted into each other. | Single object. `/books` exists for batches; not used. | `/book` 1,500 / 10s. Tick size 200 / 10s. | Top 5 bids and asks are stored; full counts are kept. No historical book route. |
| Market WebSocket `wss://ws-subscriptions-clob.polymarket.com/ws/market` | 6 seconds, 6 frames: one `book` snapshot, then five `price_change` updates. | Subscribe with `assets_ids`, `type=market`. Text `PING`/`PONG`. | Not listed on the REST rate-limit page. | Live only. The user channel was not opened. |

No 429s. Responses did not include a remaining-quota header. The documented limits are Cloudflare windows; exceeding them queues and then returns 429 with `Retry-After`. The client retries that once, up to 15 seconds.

## Hugging Face, and order books

| Question | Hugging Face sets already in `docs/polymarket-plan.md` | Official API |
|---|---|---|
| Trades with both wallets and a winner | Gregoire trades, 11 Nov 2022–29 Mar 2026, maker and taker on one row | Live, but the condition probe reached a fill on 31 Jan 2024 and returned nothing for 1 Nov 2023 or 18 Jan 2021. That matches the documented three-year condition window (about 6 Dec 2023 from this run), not the 2022 start of the datasets. Rows are one wallet at a time. |
| Prices | OHLCV through the dataset end dates | 12-hour points from at least 31 Oct 2023 in this sample, with `has_more` set. One-minute history did not cover a window 30 days back. |
| Wallets | `user_features` and PnL through 29 Mar 2026 | Current positions, a short activity page, and daily snapshots only back to 31 Dec 2025. |
| Categories and rules | `markets` / `events` columns in the Gregoire set | Description and tags from Gamma. No `category` on the sampled event. |
| Order book | Not in the Gregoire trades or the crypto fills (fills only) | Current REST snapshot and websocket updates only. |

Historical order books are still a third-party or self-recorded problem. Kalshi Eye, as already listed in `research/data_sources.md`, has Polymarket books from 15 October 2026. Nothing sampled here can rebuild depth before a capture starts. Studies that need past size at the touch (H1, a resting-order fill, or simultaneous basket depth) still need that archive or our own recorder. Trade prints and 12-hour prices do not stand in for it.

## Still open

- Polymarket US was not called.
- `has_more` was true on the 12-hour series and on the January 2024 trade, so the far end of those series was not walked.
- The November 2022 Gamma filter failed once with a 500. That month was not retried.
- `base_fee: 1000` and `feeSchedule.rate: 0.01` were both stored. The scale that links them was not checked.
- The unfiltered trade feed repeated one cached-looking page. A freshness check should use a condition id or a wallet, not the bare feed.
- Profile fields (name, bio, image) are on the wire. The Parquet sample keeps the proxy wallet and drops the profile text.
