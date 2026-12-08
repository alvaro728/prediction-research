# Data sources

Workstream 4. Last checked 4 December 2026, except the Polymarket official-API row (6 December 2026).

| Source | What it gives | Access | Gap | Used by |
|---|---|---|---|---|
| [Kalshi REST API](https://docs.kalshi.com/getting_started/historical_data) | Markets, events, series (incl. `fee_type`), trades, candlesticks, current order book; historical tier for older markets and trades | Public, no account. Confirmed working from a script on 3 Dec | No historical order book depth. Trades before the cutoff (`/historical/cutoff`, then 4 Oct 2026) move to `/historical/*` | `prlib/`, scanner, pullers |
| Kalshi WebSocket | `orderbook_delta` (full-depth book changes), `cfbenchmarks_value` (~1/s RTI plus running final-minute average), `cfbenchmarks_value_5hz` (BTC, ETH, SOL, XRP, DOGE), `trade`, `ticker` | Needs a Kalshi API key, even for public channels | Live only, so we record it ourselves | `recorder/ --mode ws` |
| Kalshi CF Benchmarks REST passthrough | Historical RTI values, tick level | API key plus account entitlement | Entitlement not yet confirmed | H1 backfill, if granted |
| [Kalshi Eye](https://github.com/KalshiEye/kalshieye-mcp) | Recorded order books as daily Parquet files, MCP server for search | Free account for search and a sample; downloads count against a plan allowance | Kalshi only since 12 Oct 2026, Polymarket since 15 Oct 2026. Pricing to check (Hugo) | H1 cross-check, H3 |
| [Polymarket user dataset](https://huggingface.co/datasets/vgregoire/polymarket-users) | Trader-level data from Akey et al. | Public on Hugging Face | Polymarket only | `polymarket/` H2/H3 cross-check, Jan-Feb 2026 (`research/polymarket_h2_h3.md`). Its `markets.has_fee` flag misses fee-charging markets, so fees are applied by date. All H1 to H11 tests in `research/polymarket_all_hypotheses.md` |
| [Polymarket official APIs](https://docs.polymarket.com/api-reference/data-api/overview) | Gamma metadata, Data API v2 trades, prices, positions, CLOB book and fees, public market WebSocket | Public, no key. Sampled 6 Dec 2026 | No historical order book. Trade history is shorter than the Hugging Face sets. See `docs/polymarket-official-api.md` | `python -m polymarket.official_poc` |
| Dune | Polymarket trade history, some Kalshi datasets | Subscription tiers | Pricing to check (Hugo) | |
| Coinbase and Kraken public tickers | One-second spot mids used as a free proxy for the CF Benchmarks RTI | Public | A proxy, not the settlement index. `recorder.analyze` reports the tracking error against each official `expiration_value` | `recorder/ --mode rest` |
| Kalshi historical endpoints | `/historical/markets/{ticker}` and `/historical/trades` for settled markets before the cutoff, e.g. KXBTC15M in Jan-Feb 2026 with `result`, `floor_strike`, `expiration_value` | Public | Trades only, no book | H6 cross-venue match (`polymarket/full.py`) |
| [Open-Meteo previous-runs API](https://open-meteo.com/en/docs/previous-runs-api) | Hourly forecasts as issued 1 and 2 days earlier (`temperature_2m_previous_day1/2`) for any coordinate | Free, no key | Model grid point, not the station | H10 on Polymarket |
| [PollyWetter station table](https://pollywetter.com/stations) | Settlement airport (ICAO) for each Polymarket temperature city | Public page | Current list; early-2026 stations may differ | H10 |
| FRED and agency sites | Economic releases and weather for H7 | Free | None known | H7 |
