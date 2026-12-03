# Akey, Grégoire, Harvie & Martineau, CEPR DP21615

Link: https://cepr.org/publications/dp21615
Read by: _
Status: seeded from plan, not yet checked against the paper

1. **Claim.** Profits on Polymarket are concentrated: the top 1% of profitable users take 76.5% of profits. Winners mostly use limit orders; losers mostly use market orders.
2. **Data.** 588 million Polymarket trades, $67 billion volume. Trader-level data published on Hugging Face (vgregoire/polymarket-users).
3. **Method.** Trader-level P&L attribution by order type and account.
4. **What we can test.** H3: maker vs taker returns on Kalshi trade data (taker_side field). Default to resting orders; price-taking strategies must prove themselves.
5. **What does not transfer to Kalshi.** Dollar figures and on-chain account identity. Kalshi trade data has no account IDs, so only the maker/taker split transfers, not the per-trader concentration.

## Reading notes

