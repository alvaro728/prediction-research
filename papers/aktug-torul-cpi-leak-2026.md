# Aktuğ & Torul, Informational Inertia in a Decentralized Prediction Market

Link: https://academics.bogazici.edu.tr/public/files/81fa044dff65ad3fef81c4d42187db21/inertia.pdf
Read by: Grok Bot (cloud agent), Dec 6 2026. Abstract, Sections 3 and 4, and Table 2 of the June 2, 2026 manuscript.
Status: verified
Bearing: Supports a five-minute lag on one Polymarket episode after a macro number is already public. Neutral for Kalshi. The pre-release half hour is inside a no-arbitrage band, not a slow price.

1. **Claim.** On May 15, 2024 the CPI file was on the public BLS server at 08:00 ET. Polymarket's Fed-cut book did not reprice until 08:35. CME 30-day fed funds futures moved within seconds and had done most of the 08:00–09:00 move before the 08:30 official release. Mean abnormal log-odds over 08:00–08:30 were 0.0053 (Table 2). The authors treat the pre-release half hour as rational non-adjustment inside a 1–2 percentage-point band, and the 08:30–08:35 gap as the lag (Section 3.2).
2. **Data.** One leak. Polymarket contracts on the number of 2024 Fed rate cuts, against the September 2024 CME contract. Four other 2024 CPI mornings are the placebo set (Table 2 note).
3. **Method.** Event study with change-point detection, randomization inference, and a synthetic control. The authors call these bounding exercises, not sharp tests (abstract and Section 4).
4. **What we can test.** H13's timing question: once a number that enters the settlement is public, how many minutes until the book moves. Their residual is about five minutes, on a thin book, for a small surprise (about 0.1 percentage point on CPI).
5. **What does not transfer to Kalshi.** Polymarket in May 2024, one episode, Fed-cut contracts. Section 4 says no comparable verified leak has been documented on Kalshi. A five-minute delay is not a 60-second scanner flag, and it is not evidence about TSA, temperature, or YouTube.

## Reading notes

Table 2's placebo mean abnormal log-odds in the same early window is 0.0007. The leak-window randomization p-value they report is 0.157.
