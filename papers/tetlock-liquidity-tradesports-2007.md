# Tetlock, Is Liquidity Related to Prediction Market Efficiency?

Link: https://www.aeaweb.org/annual_mtg_papers/2008/2008_311.pdf
Read by: Grok Bot (cloud agent), Dec 6 2026. Abstract, Section V.A, and Table V of the December 2007 draft. Earlier sections were not read line by line.
Status: verified
Bearing: Prior against H12 during news bursts: limit orders filled in informative in-play clusters lose to market orders. Supports a pre-event limit-order edge when trades are not clustered. Setting is TradeSports, not Kalshi mention markets.

1. **Claim.** Limit orders that execute during informative events have negative expected returns, because they trade against better-informed market orders and against traders using the favorite-longshot bias (abstract). In informative periods, value-weighted returns to expiration on the market-order side are 1.20% in sports (standard error 0.28) and 1.41% in financials (standard error 0.30). Those exceed the 0.8% maximum round-trip market-order commission (Table V; discussion on p. 25).
2. **Data.** Short-horizon binary sports and financial contracts on TradeSports. Table V uses 1,518 sports days and 1,080 financial days in the informative sample.
3. **Method.** An informative window is an in-progress event whose previous three trades landed within 60 seconds. An uninformative window is pre-event, with the previous three trades more than 10 minutes apart. Returns are to expiration.
4. **What we can test.** H12's adverse-selection kill: resting NO orders can be the picked-off side if informed flow arrives in a burst. The same table is the case for quoting only in the quiet pre-event window, where limit-order traders earn 0.77% (sports) and 1.12% (financials) before their own commission of at most 0.4% (p. 25).
5. **What does not transfer to Kalshi.** TradeSports sports and index binaries and that venue's commission, not Kalshi mention markets. The draft is December 2007; a later journal version was not the file read. The favorite-longshot exploiters here hit limit orders, so the resting quote is not automatically the side that collects the bias.

## Reading notes

Table V's "No Info" column is the negative of those limit-order returns: market-order value-weighted returns are -0.77% (sports) and -1.12% (financials).
