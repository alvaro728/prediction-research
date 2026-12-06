# Angelini & De Angelis, When Do Markets Fully Process Public Information?

Link: https://arxiv.org/abs/2606.07811
Read by: Grok Bot (cloud agent), Dec 6 2026. Abstract, Section 2, Section 5 (Tables 5 and 6), the start of Section 6, and the Appendix B summary on p. 18 of the June 2026 PDF. Not every appendix table.
Status: verified
Bearing: Supports H16's underreaction of NBA midpoints, and the drift over the following minutes. Prior against a tradable edge: buying the ask and selling the bid loses (p. 18). Same venue, one-minute bars, not a 5–10 second latency.

1. **Claim.** A one-minute change in a play-by-play win probability moves the Kalshi midpoint by 0.630 with no controls and 0.638 with controls, and both reject one-for-one (Table 5, p. 16). The missed piece predicts later prices. At five minutes, a 10 percentage point gap predicts a 2.0 point move in the midpoint and a 4.6 point move net of later benchmark changes (Table 6, p. 17). Executable returns that buy the ask and sell the bid are negative (p. 18).
2. **Data.** Kalshi NBA winner contracts, April 15, 2025 to May 25, 2026: 1,438 games, 2,876 contracts, 409,512 contract-minutes (Table 1). The updating regression has 356,769 observations and 1,438 game clusters (Table 5).
3. **Method.** An out-of-sample logit benchmark from the public game state, fit with five-fold cross-fitting by game, excluding the live Kalshi price. Its Brier score is 0.164, the same as the live midpoint (p. 15). The regression is the one-minute price change on the one-minute benchmark change.
4. **What we can test.** H16: after a public play-by-play shock, does the midpoint keep drifting, and does that drift beat the taker fee plus half the spread. The paper already runs the cost version and finds the midpoint drift does not survive crossing the spread. Its horizons are 1 to 15 minutes, not 5–10 seconds.
5. **What does not transfer to Kalshi.** The contracts are Kalshi NBA winners, so the venue matches. It is not NCAA. One-minute mids cannot show whether a trader who reacts in 5–10 seconds is early or late. In clutch states the coefficient falls to about 0.51 (p. 18), so a pooled NBA number overstates the response late in close games. Maker fees on the big sports series are outside this test.

## Reading notes

The abstract's "about 0.64" is the Table 5 coefficient 0.638. At fifteen minutes the raw and net-of-benchmark effects of a 10 point gap are 2.4 and 4.8 points (p. 17).
