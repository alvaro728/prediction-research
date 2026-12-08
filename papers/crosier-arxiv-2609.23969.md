# Crosier, Prediction Markets Beat the Weather Forecast on Tomorrow's High Temperature

Link: https://arxiv.org/abs/2609.23969
Read by: Grok Bot (cloud agent), Dec 6 2026. Abstract and Sections 1–5 of the September 20, 2026 PDF, including Tables 1–3. The appendix was not read.
Status: verified
Bearing: Prior against H13 for published weather forecasts. Kalshi's implied high leads the National Blend of Models through the target morning, and the market does not jump when that forecast updates. The study stops before the afternoon peak, so it does not test H13's post-peak station window.

1. **Claim.** Across seven cities the Kalshi-implied daily high beats the National Blend of Models at every reported anchor. Opening-hour root-mean-square error is 2.44°F against 2.70°F for the Blend (+9.8%); at the Blend's final bulletin it is 1.88°F against 2.12°F (+11.4%). A one-standard-deviation disagreement of 1.49°F moves the Blend 0.063°F toward the market, while a typical Blend revision of 0.43°F moves the market 0.016°F (Table 2; Section 5).
2. **Data.** 7,590 Kalshi city-days through August 12, 2026, settling on the National Weather Service climate report for a named station (Table 1). The comparison ends at 13:00 UTC on the target day, when the Blend posts its last maximum-temperature bulletin (Section 2.2).
3. **Method.** Hourly market-implied mean versus archived public forecasts. Root-mean-square error, and two regressions of forecast revisions on the market-forecast gap (equation 7).
4. **What we can test.** Whether a day-ahead or morning temperature price lags the public forecast. Crosier's answer on this sample is no. It does not test the H13 window after the station has already logged the day's high.
5. **What does not transfer to Kalshi.** The temperature contracts are Kalshi, and settlement is the same station report H13 names for city highs. Miami is the exception: the market does not beat the Blend there (Section 4). Nothing in the paper covers TSA, YouTube views, or snowfall. The clock stops at the morning bulletin, before the partial observation H13 is about.

## Reading notes

Chicago check in Section 5: when the Blend revises by 1°F, the market has moved 0.011°F in the prior 45 minutes and 0.007°F afterward, with no jump at publication.
