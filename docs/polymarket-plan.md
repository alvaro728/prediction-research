# Polymarket data plan

See the [official public API proof of concept](polymarket-public-api.md) for the bounded capture, DuckDB queries and historical coverage comparison.

Status: Phase 1 done 4 December 2026. H2 and H3 cross-checks (`research/polymarket_h2_h3.md`), then every hypothesis H1 to H11 on Jan-Feb 2026 trades (`research/polymarket_all_hypotheses.md`; H7 not testable). H1 used the Gregoire trades rather than the crypto fills dataset, since they cover the same windows with addresses. The user_features "who wins" profile is next. Written 4 December 2026 after Hugo's note that "Polymarket we should def get all" and that most research papers use the on-chain corpus.

## Why Polymarket

Kalshi trade data is public (the dashboard runs on it), but it has no trader identity. Polymarket settles on Polygon, so every fill carries a maker and taker address. That lets us test the "who wins" questions behind H3 directly instead of inferring them from prices. Polymarket results are evidence about mechanics, not a pass for a Kalshi hypothesis: kill rules are still judged on Kalshi data after Kalshi fees.

## Sources

| Source | What it has | Coverage | Size and access | Notes |
|---|---|---|---|---|
| [Akey, Gregoire, Harvie and Martineau user data](https://huggingface.co/datasets/vgregoire/polymarket-users) ([docs](https://www.vincentgregoire.com/polymarket-users-data/)) | `trades` (day-partitioned, maker and taker address, `taker_bought`, `winner`, category), `markets`, `events`, `predictions`, `user_features` (87 columns), `user_pnl_summary`, daily PnL panels, OHLCV 1d/1h/5m | 11 Nov 2022 to 29 Mar 2026 | Public on Hugging Face. `user_pnl_summary` alone is about 424 MB. Download by partition, not the whole repo | CC-BY 4.0 for the processed data; cite [the paper](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=6443103). Polymarket API fields stay under Polymarket's terms |
| [Polymarket crypto fills v1](https://huggingface.co/datasets/krish301/polymarket-crypto-trades-v1) | Raw `OrderFilled` events per window for BTC, ETH, SOL Up/Down markets, plus Gamma metadata with `priceToBeat` and `finalPrice` | 5-min and 15-min windows, 1 Mar to 28 Apr 2026 | 21.7 GB on the Hugging Face page; the README lists BTC/15m alone at 30.0 GB compressed, so check before pulling. Has a per-window index | No licence stated. About 23% of metadata files lack `eventMetadata`; fills only, no cancels or order creation |
| [Polymarket-v1 database](https://arxiv.org/pdf/2606.04217) | Full-history trades and markets | 21 Nov 2022 to 28 Apr 2026 | Hugging Face `TimeSeventeen/Polymarket-v1` | Cross-check for the Gregoire trades |
| [Goldsky Polymarket subgraphs](https://docs.goldsky.com/chains/polymarket) | Order fills, positions, PnL | Live, including after the April 2026 v1 cutover | Free endpoints with rate limits | Use for anything after the static datasets end |

## Phase 1: small, selective pulls

1. `polymarket/` package with a loader that reads Hugging Face parquet partitions by date range, so we never mirror a full dataset.
2. Raw files go under `data/polymarket/` (git-ignored by the existing `data/*` rule). Only small derived tables are committed.
3. First pulls: `markets`, `events`, `predictions` and `user_features` (all single files), plus `trades` for one month. For crypto fills, one week of BTC 15-minute windows using `_index/trades_by_window.jsonl`.
4. Add each source to `research/data_sources.md` once it is actually used.

## Phase 1 tests

| Test | Data | Question | Comparable Kalshi figure |
|---|---|---|---|
| H3 with identity | Gregoire `trades` | Do maker addresses that sell longshots (under 10 cents) earn more than takers who buy them, after Polymarket fees, and is it concentrated in a few addresses? | Maker on NO vs YES longshots +2.05 cents (CI 0.82 to 2.98) |
| H2 on Polymarket | Gregoire `trades` with `winner` | Is the traded-price vs settle-rate gap for longshots bigger than costs, by category? | Gap 1.97 cents vs cost 2.22 cents, inside costs |
| H1 on Polymarket | Crypto fills v1 | Does buying 90 cent+ in the final minute of 15-minute BTC windows pay after fees? Settlement is Chainlink, not CF Benchmarks, so expect a different answer | Final-minute taker −0.59 cents (CI −1.74 to +0.35) |
| Who wins | `user_features`, `user_pnl_summary` | What do the profitable addresses do (maker share, holding time, category focus)? Feeds the H3 and H9 designs | None yet |

Same methods as the Kalshi notebooks: market-clustered bootstrap, `n = 2000`, seed 7, fees applied per Polymarket's schedule for the period (taker fees started in Q4 2024 on some markets, so the dataset's no-fee panels matter).

## Kalshi side

Hugo is setting up a Kalshi API account. A read-only key is enough and is what the ground rules allow. It unlocks the WebSocket order book and the CF Benchmarks index channel for `recorder/ --mode ws`, which is the missing piece for H1 and for a resting-order fill simulation for H3.

## Official API sample

`docs/polymarket-official-api.md` records a small read-only pass over Gamma, Data API v2, and the CLOB market socket. The Hugging Face loaders above stay the source for the Jan-Feb 2026 studies. The official APIs add live markets, a short trade window, wallet positions, and the current book. They do not replace the historical datasets, and they do not serve historical order books.

## Open questions

- Who hosts the larger pulls if they outgrow a laptop (Hugo owns tooling).
- Whether the crypto fills dataset's missing licence matters for anything beyond internal research.
- Whether to add Polymarket panels to the dashboard or keep them in notebooks until a result is worth showing.
