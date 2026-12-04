# Data sources

Workstream 4. Last checked 3 December 2026.

| Source | What it gives | Access | Gap | Used by |
|---|---|---|---|---|
| [Kalshi REST API](https://docs.kalshi.com/getting_started/historical_data) | Markets, events, series (incl. `fee_type`), trades, candlesticks, current order book; historical tier for older markets and trades | Public, no account. Confirmed working from a script on 3 Dec | No historical order book depth. Trades before the cutoff (`/historical/cutoff`, then 4 Oct 2026) move to `/historical/*` | `prlib/`, scanner, pullers |
| Kalshi WebSocket | `orderbook_delta` (full-depth book changes), `cfbenchmarks_value` (~1/s RTI plus running final-minute average), `cfbenchmarks_value_5hz` (BTC, ETH, SOL, XRP, DOGE), `trade`, `ticker` | Needs a Kalshi API key, even for public channels | Live only, so we record it ourselves | `recorder/ --mode ws` |
| Kalshi CF Benchmarks REST passthrough | Historical RTI values, tick level | API key plus account entitlement | Entitlement not yet confirmed | H1 backfill, if granted |
| [Kalshi Eye](https://github.com/KalshiEye/kalshieye-mcp) | Recorded order books as daily Parquet files, MCP server for search | Free account for search and a sample; downloads count against a plan allowance | Kalshi only since 12 Oct 2026, Polymarket since 15 Oct 2026. Pricing to check (Hugo) | H1 cross-check, H3 |
| [Polymarket user dataset](https://huggingface.co/datasets/vgregoire/polymarket-users) | Trader-level data from Akey et al. | Public on Hugging Face | Polymarket only | `polymarket/` H2/H3 cross-check, Jan-Feb 2026 (`research/polymarket_h2_h3.md`). Its `markets.has_fee` flag misses fee-charging markets, so fees are applied by date |
| Dune | Polymarket trade history, some Kalshi datasets | Subscription tiers | Pricing to check (Hugo) | |
| Coinbase and Kraken public tickers | One-second spot mids used as a free proxy for the CF Benchmarks RTI | Public | A proxy, not the settlement index. `recorder.analyze` reports the tracking error against each official `expiration_value` | `recorder/ --mode rest` |
| FRED and agency sites | Economic releases and weather for H7 | Free | None known | H7 |
