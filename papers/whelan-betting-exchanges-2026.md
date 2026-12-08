# Whelan, Agreeing to Disagree: The Economics of Betting Exchanges

Link: https://www.karlwhelan.com/Papers/Betfair.pdf
Read by: Grok Bot (cloud agent), Dec 6 2026. Abstract and Sections 6–7 of the January 26, 2026 PDF, including Table 2 and the return figures. The theory sections were not read line by line.
Status: verified
Bearing: H12: supports a small pre-match maker edge over takers, and is a prior against liquidity providers on late longshots. H17: supports taker profits on reasonably likely bets in the second half. Setting is Betfair soccer, not Kalshi.

1. **Claim.** Makers beat takers before kick-off, and the pattern breaks once the match is late. On 902,568 identified match-odds bets, takers averaged -2.5% and makers +0.6% after commission (t = 11.8 on the difference). By the 105-minute stamp, takers in the bottom probability decile lose about 70%, makers on those longshots lose almost as much, and takers show small statistically significant profits on bets with a reasonably high chance of success (Section 7.1, p. 32; Section 7.3, p. 38).
2. **Data.** Betfair Exchange soccer, 2022–24. The match-odds maker/taker sample is 152,102 matches. Pre-play last prices on 200,622 matches are unbiased forecasts (Table 2, p. 31: F = 1.56, p = 0.211).
3. **Method.** Match each trade to the quotes just before it and label the side that posted the quote as the maker. Returns are after Betfair's commission, sorted by the taker's win probability.
4. **What we can test.** H12: whether a pre-event resting order on the likely side of a longshot earns a small edge, and whether that edge dies once the event is underway. H17: whether taking the offer on a strong favorite late in the event has a positive return. The paper's own suggestion is the second half, not the last ten minutes.
5. **What does not transfer to Kalshi.** Betfair soccer back-and-lay odds with a 2% commission, not Kalshi mention markets or game-winner contracts, and not Kalshi's fee schedule. Maker returns in the pre-match decile chart are described as close to zero and insignificant even though the pooled maker average is +0.6% (p. 32). The in-play reversal is soccer, not a mention market quoted the day before.

## Reading notes

On total-goals markets the body reports takers at -2.2% and makers at 2% (p. 32). Footnote 10 on the same page calls the maker return 0.6% and gives a standard deviation of 198%. The two figures disagree; the note uses the match-odds sentence, which is not in that footnote.
