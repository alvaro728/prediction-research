# Brown, Reade & Vaughan Williams, When Are Prediction Market Prices Most Informative?

Link: https://centaur.reading.ac.uk/77453/1/poll-releases-v2.pdf
Read by: Grok Bot (cloud agent), Dec 6 2026. Abstract, Section 1, Section 4, and Table 1 of the accepted manuscript (May 21, 2018) of the International Journal of Forecasting article, 2019, DOI 10.1016/j.ijforecast.2018.05.005.
Status: verified
Bearing: Supports a short window of worse prices right after a public release. Neutral on H13's lag behind a numeric nowcast: the mechanism is noise traders, and the market is Intrade elections, not Kalshi.

1. **Claim.** A Gallup release pulls in inexperienced traders, and price efficiency gets worse before it recovers. In the hour after the 1pm release the Mincer-Zarnowitz slope rises from 1.24 to 1.37, then falls to 1.3 the next hour (Section 4.2). Table 1's baseline price coefficient is 1.235 and the 1pm–2pm interaction is 0.136.
2. **Data.** Every Intrade transaction on US national and state election contracts, 2008–2012, matched to Gallup releases. The outcome regression in Table 1 has 952,141 observations.
3. **Method.** Mincer-Zarnowitz regression of the outcome on price, with hour dummies around the release. Trader experience is prior trade count.
4. **What we can test.** Whether a scheduled public release leaves a mispricing window of about an hour. The paper's window is much longer than H13's 60-second flag, and the error is a steeper favorite-longshot slope, not a gap versus a data-implied probability.
5. **What does not transfer to Kalshi.** Intrade election contracts and Gallup polls, not Kalshi series whose settlement number is partly observed before the close. A higher slope is not a tradable quote against TSA counts or a station temperature.

## Reading notes

The abstract's mechanism is the one in Section 1: inexperienced traders respond to the fact of a poll, and experienced traders correct part of the mispricing in the following hours.
