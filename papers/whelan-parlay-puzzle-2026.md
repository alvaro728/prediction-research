# Whelan, The Parlay Puzzle: Expected Utility and Multi-Leg Betting

Link: https://www.karlwhelan.com/Papers/Parlays.pdf
Read by: Grok Bot (cloud agent), Dec 6 2026. Abstract, introduction, and Table 1 of the May 2026 PDF. The staking derivations were not checked line by line.
Status: verified
Bearing: Neutral on H15's test against the product of Kalshi leg prices. Supports the separate fact that sportsbook parlays take about four times as much of the stake as other bets. Setting is New Jersey sportsbooks, not Kalshi.

1. **Claim.** Bettors lose a much larger share of parlay stakes than of other stakes. In 2025 New Jersey sportsbooks kept 19.2% of parlay handle ($755 million gross gaming revenue on $3,942 million) and 4.9% of non-parlay handle. Parlays were 32% of stakes and 65% of sportsbook profit (Table 1 and the introduction, pp. 2–3).
2. **Data.** New Jersey gaming-commission totals, 2021–2025. No exchange order book and no leg prices.
3. **Method.** The table is an accounting identity, gross gaming revenue divided by handle. The rest of the paper is a CRRA staking argument. The introduction states the result: below a one-third chance per leg, separate bets beat a parlay, and between one-third and one-half the best parlay has two legs. Those derivations were not re-checked.
4. **What we can test.** Only the background for H15: multi-leg products are where the house take sits in sportsbooks. It does not replace the comparison of a Kalshi combo with the product of its leg mids.
5. **What does not transfer to Kalshi.** A sportsbook hold, including same-game parlays, is not an exchange markup over the product of the venue's own leg prices. A 19.2% hold is not a one-cent gap. The optimal-leg-count math assumes the bettor has an edge on every leg, which is the opposite of the H15 test.

## Reading notes

The "about four times" line in the abstract matches 19.2 / 4.9 for 2025. Earlier years in Table 1 are in the same range (parlay hold 17.5% to 18.4%; non-parlay 3.3% to 5.0%).
