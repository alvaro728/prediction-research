# Moshrefi, Prices, Probabilities, and Parlays: Systematic Bias in Sports Prediction Markets

Link: https://arxiv.org/abs/2607.14430
Read by: Grok Bot (cloud agent), Dec 6 2026. Full text of the arXiv PDF (8 pages), including Sections IV and V and Table I.
Status: verified
Bearing: H15: supports overpricing once a parlay has about five or more legs, and in the parlay calibration curve; neutral for the typical 2–4 leg combo, whose median ratio is at or slightly under 1. H17: supports underpriced favorites in the final ten minutes before settlement. Same venue. The paper does not report taker profit after fees.

1. **Claim.** Two separate failures of reading a Kalshi sports price as a probability. In the final ten minutes, contracts at 10–40 cents almost never win, the curve jumps near 50 cents, and prices near 1 win more often than the price; the 5-minute-bucket power-law exponent sits between 1.27 and 1.31 across the three leagues (Section IV, p. 4). Cross-game parlays, restricted to legs that are themselves well calibrated, have median price-over-leg-product ratios of 0.991, 0.995, and 0.999 at 2, 3, and 4 legs, then 1.005 at 5 legs and 1.223 at 10 (Table I). A parlay priced at 0.30 wins about 24% of the time (Section V-C).
2. **Data.** Moneyline trades from early March to mid-May 2026: 13,009,643 NBA, 7,148,254 MLB, 2,819,289 NHL, about 23 million in total (Section III-A). Parlays are April 29 to May 13, 2026: 12,639 trades after filters, from 153,173 that had a leg trade within 300 seconds (Section V-A).
3. **Method.** Calibration curves inside time-to-expiry buckets, with power-law, Platt, and Prelec-II fits. Parlay overpricing is the executed parlay price divided by the product of contemporaneous leg prices. Legs must be 30 to 240 minutes from expiry and must be different games.
4. **What we can test.** H15: compare each combo with the product of its leg mids, and split by leg count, because the markup is not in the 2–4 leg median. H17: taker buys of the high-priced side in the last ten minutes. The paper's clock is time to settlement. It reports win rates, not profit after the taker fee, and not the 85–99 cent band on its own.
5. **What does not transfer to Kalshi.** Same exchange, but only NBA, MLB, and NHL moneylines in one stretch of 2026. The parlay sample is cross-game and fifteen days. Pooling every combo, the median ratio is 0.996 and the mean is 1.028 (interval 1.017 to 1.039), so a test that does not split on leg count can call the book fair. Time to settlement is not the actual game end, which is the clock H17 asks for.

## Reading notes

The overall median of 0.996 is pulled by the 5,846 two-leg trades. The mean ratio at 10 legs is 3.078 with a standard deviation of 7.439; the paper treats means past 8 legs as tail-driven and leans on the median (Table I note in Section V-B).
