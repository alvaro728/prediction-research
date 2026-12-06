# R2: Market-wide opportunity discovery (6 December 2026)

Scope: every open, non-combo Kalshi market, pulled from the public API without a key on Sunday 6 December 2026 at about 20:10 UTC (17,449 series, 17,765 events, 181,308 markets). Dollar volume is contracts traded in the last 24 hours times the mid price. A Sunday snapshot overstates NFL and understates weekday series (mentions, macro, TSA), so the 14-day settled volumes below correct for that.

The point of this pass is to find where an edge is most plausible before we spend time on tests: thin books, settlement on public data we can read before the market closes, and rules that differ from Polymarket.

## By category

| Category | Series | Markets | Two-sided | $ traded, 24h | Open interest | Median spread | Maker-fee markets |
|---|---|---|---|---|---|---|---|
| Sports | 1,226 | 108,239 | 43% | $60.7M | $106.1M | 5c | 4,199 |
| Crypto | 93 | 5,070 | 24% | $2.23M | $6.1M | 4c | 1 |
| Economics | 461 | 4,855 | 81% | $850k | $13.6M | 8c | 441 |
| Entertainment | 336 | 9,577 | 54% | $654k | $10.9M | 5c | 0 |
| Climate and Weather | 179 | 1,623 | 73% | $531k | $1.37M | 4c | 0 |
| Elections | 720 | 25,455 | 69% | $400k | $27.3M | 5c | 0 |
| Politics | 956 | 4,439 | 81% | $320k | $9.0M | 6c | 0 |
| Financials | 600 | 16,543 | 43% | $320k | $5.3M | 9c | 666 |
| Science and Technology | 147 | 1,498 | 63% | $160k | $3.9M | 6c | 105 |
| Commodities | 49 | 1,526 | 54% | $25k | $398k | 5c | 0 |
| Mentions | 127 | 1,829 | 100% | $18k | $162k | 8c | 0 |

Two-sided means a bid and an ask are both showing. Median spread is over two-sided markets only. 175,896 markets charge the standard quadratic taker fee and 5,412 also charge makers (`quadratic_with_maker_fees`).

What this says:

- Sports is 93% of the day's dollars. It is also where professional market makers and sportsbook prices anchor Kalshi ([TrueEdge Wire, 509 games](https://www.trueedgewire.com/article/exchanges-vs-sportsbooks-best-price-after-fees-509-games); [Blockworks](https://app.blockworks.com/report/from-betting-to-trading-how-kalshi-is-reshaping-sports-markets)). Only the narrow ideas from the papers (H16, H17) look worth testing there.
- Economics and Financials have the widest median spreads (8-9c) and most of the non-sports maker-fee markets. Wide books with fees on both sides suit patient makers but cut into H11.
- Mentions books are always two-sided but small ($162k open interest across 1,829 markets). Whatever H12 earns has little capacity.

## Most traded non-sports series

| Series | What settles it | Frequency | $ traded, 24h | Open interest | Median spread |
|---|---|---|---|---|---|
| KXBTCD | CF Benchmarks bitcoin index at the hour | Hourly | $1.62M | $1.06M | 1c |
| KXFEDDECISION | FOMC decision (maker fees) | Per meeting | $461k | $6.75M | 1c |
| KXRAIN | NYC rain at Central Park (The Weather Company) | Daily | $316k | $187k | 1c |
| KXBTC15M | 60-second BRTI average, 15-minute window | 15 min | $222k | $422k | 1c |
| KXRT | Rotten Tomatoes Tomatometer at a date | Per film | $139k | $1.28M | 1c |
| KXISRAELPM | Next Israeli PM, media-settled | One-off | $109k | $1.65M | 1c |
| KXAAAGASW | AAA national average regular gas | Weekly | $95k | $400k | 1c |
| KXGGNOM | Golden Globes nominations | One-off | $85k | $253k | 4c |
| KXTIME | TIME Person of the Year | Annual | $77k | $962k | 1c |
| KXAAAGASD | AAA national average regular gas | Daily | $73k | $46k | 1c |
| KXBABELMANDEBWEEKLY | IMF PortWatch transit calls | Weekly | $65k | $97k | 2c |
| KXYTVIEWSHIGH / KXYTVIEWSW | YouTube Charts global daily views | Monthly / weekly | $44k / $35k | $315k / $163k | 3c |
| KXHORMUZWEEKLY | IMF PortWatch transit calls | Weekly | $22k | $91k | 4c |

## Wide books with money in them

Non-sports series with a median spread of 8c or more, at least half the markets two-sided and $20k+ of open interest:

| Series | Title | Markets | Open interest | Median spread |
|---|---|---|---|---|
| KXFEDFUNDSYEAR | Fed funds rate at year end | 210 | $102k | 48c |
| KXGDPNOM | Nominal GDP | 159 | $65k | 8c |
| KXEBOLACOUNTRY | Countries reporting an Ebola case | 39 | $41k | 8c |
| KXCONGRESSTESTIFY | Congress testimony this year | 34 | $36k | 10c |
| KXHOUSERUNOFFTURNOUT | House runoff turnout | 19 | $30k | 9.5c |
| KXDDR5EMS | Monthly DDR5 chip price | 490 | $25k | 9c |
| KXNASDAQ100MINMON | Nasdaq-100 monthly minimum | 50 | $21k | 54.5c |
| KXLFPRATEEOY | Labour-force participation at year end | 187 | $20k | 10c |
| KXTRUMPMEETM | Trump meetings, monthly | 20 | $20k | 8c |

KXFED (fed funds after each meeting) has a 37c median spread across 236 strikes. These books are wide because nobody quotes the far strikes, not because the answer is uncertain. A maker who can price them from futures (KXFED, KXFEDFUNDSYEAR) or from options (KXNASDAQ100MINMON) would be the only quote. Capacity is small. This is H9 with a real fair value, folded into H18.

## Settled by data we can read before close

Grouped by the settlement source named in each series' rules:

| Source | Series | Markets | $ traded, 24h | Open interest | Median spread |
|---|---|---|---|---|---|
| The Weather Company / NWS | 149 | 1,416 | $499k | $587k | 7c |
| Carbon Arc (foot traffic, app downloads) | 143 | 1,274 | $239k | $1.23M | 6c |
| AAA gas prices | 76 | 605 | $213k | $757k | 13c |
| Rotten Tomatoes | 3 | 154 | $140k | $1.28M | 6c |
| IMF PortWatch | 11 | 215 | $126k | $511k | 4c |
| YouTube Charts | 10 | 580 | $80k | $480k | 4c |
| BLS (CPI, jobs) | 103 | 1,686 | $41k | $1.83M | 7c |
| Library of Congress (bills) | 151 | 1,514 | $41k | $1.67M | 5c |
| LM Arena | 7 | 104 | $28k | $1.85M | 4c |
| Spotify | 28 | 578 | $27k | $369k | 5c |
| Billboard | 49 | 2,018 | $19k | $622k | 4c |
| Fiscal.ai (company KPIs) | 269 | 3,200 | $12k | $642k | 8c |

Carbon Arc and Spice Data series settle on paid data, so we cannot see what the settler sees. Skip them.

Where part of the answer is public before close (H13):

- **KXTSAW**: the weekly average of TSA screenings for the week ending 6 December closes 7 December at 04:59 UTC. TSA posts each day's count the next morning, so six of seven days are public at close. The market is thin ($501 a day, 10% two-sided). The test is whether the price is ever wrong by more than the fee when it can be checked, not whether we can trade size.
- **KXHIGHNY / KXRAIN**: settle on the CLINYC climate report. After the afternoon peak, hourly station observations show most of the answer.
- **KXYTVIEWSW**: YES if the artist passes the strike "at any point" in the week, so a single public daily number settles YES early.
- **KXEIACRUDEW**: EIA's Wednesday crude-stocks number. API's Tuesday estimate is reported the night before.
- **KXAAAGASW / D**: AAA posts the national average daily. The weekly market on the 7 December price is close to settled by 6 December. H14 covers the longer horizon.

## Shipping: IMF PortWatch (new H19)

KXBABELMANDEBWEEKLY and KXHORMUZWEEKLY settle on the number of chokepoint transit calls in a Monday-to-Sunday week "as reported by the IMF PortWatch". PortWatch builds those counts from ship-tracking (AIS) signals and updates them weekly, on Tuesdays at 9 AM ET ([PortWatch data and methodology](https://portwatch.imf.org/pages/data-and-methodology)). The Kalshi markets close on Tuesday at 15:00 UTC (10 AM ET). So the measured week ends about a day and a half before close, the count exists in AIS data during the week, and the official number lands an hour before close. Third-party mirrors describe the data as running "a few days to a week behind" ([FactIQ catalogue](https://www.factiq.com/catalog/portwatch/portwatch_chokepoints)). Counting ships ourselves from AIS is the "shipping" external-data item on the roadmap, aimed at an actual Kalshi market.

Risks: PortWatch revises its counts and its chokepoint boundaries (the methodology page lists several revisions this year), so our count will not match theirs exactly. Free AIS coverage of the Red Sea and the Gulf may be patchy. Spoofing near Hormuz is common. The first test is just whether a free AIS count tracks PortWatch's published weekly number closely enough. If it doesn't, kill H19.

## Structure that differs from Polymarket

- Kalshi 15-minute crypto settles on a 60-second BRTI average, while Polymarket settles on one Chainlink print. The Polymarket H1 kill transfers weakly. Kalshi's 15-minute commodity markets (gold, WTI, silver) settle on one Pyth one-minute close, so they resemble Polymarket's mechanics more than Kalshi's crypto markets do.
- Kalshi pays a variable 3.50% APY on cash and open positions ([Kalshi help center](https://help.kalshi.com/en/articles/13823847-apy-on-kalshi)), so H8 is measured against zero, not against cash.
- Maker fees on KXFEDDECISION, KXCPI, KXFED, KXPAYROLLS, KXU3, KXGDP, KXAAAGASM, KXLLM1 and the large sports series. Any maker test has to price them per series.
- Combos (KXMVE) charge takers a 2x fee multiplier and are sold by RFQ. H15 depends on whether we can be the seller.

## Ranked shortlist

Ranked on cost to test, how cleanly it can be killed, and whether the mechanism holds on Kalshi:

| Rank | Idea | Cost | Why it ranks here |
|---|---|---|---|
| 1 | H13 partly observed outcomes (TSA, CLINYC weather, YouTube, EIA) | Low: free data plus the existing scanner | The mechanism is mechanical, the data is free, and a week of logging decides it |
| 2 | H12 mention-market NO maker | Low: public Kalshi trades | Strong published claims for and against; a pre-registered holdout settles it |
| 3 | H19 PortWatch strait traffic vs our AIS count | Medium: AIS feed | Real external data, $126k a day across the series, and an obvious publication gap |
| 4 | H11 macro longshots on Kalshi | Low once the key or public trades are in | Only survivor of the Polymarket pass, but post-hoc and probably over-precise |
| 5 | H18 Fed decision vs FedWatch | Low: daily recording | $6.75M of open interest; likely efficient, cheap to check |
| 6 | H17 sports favourites, last 10 minutes | Low | One paper; cheap to check on public trades |
| 7 | H14 AAA gas vs wholesale | Low | Known effect; the market may already price it |
| 8 | H15 combos, H16 in-game | High | Feasibility (RFQ seller) and engineering first |

## Recommendation for R3

Run **H13** and **H12** as the two experiments.

- **H13** is the cheapest falsifiable test we have. Add a "data-implied probability" check to the scanner for KXTSAW, KXTSAD, KXHIGHNY, KXRAIN and KXYTVIEWSW. Log every case where the price differs from the data-implied probability by more than taker fee plus half the spread, with size and how long it lasts. Kill if there are fewer than 5 a week at $50+ lasting 60 seconds. Needs no key, and Hugo owns the scanner.
- **H12** needs a written pre-registration first (series list, price band, entry time, fee per series, trade-through fill rule, holdout months), then a run on settled mention markets after the cutoff. It uses public trades only, with Alvaro as owner.

Keep H11 as the Gate 2 lead, but re-run its Polymarket interval by event before quoting it. Start H18 recording before the 9 December decision because it costs nothing. Start H19 with the AIS feasibility check alone.

## 14-day settled volume

To correct the Sunday bias, a second pull took every non-combo market that settled between 22 November and 6 December 2026: 1,493,562 markets. The figures are contracts traded over each market's life ($1 notional each), so long-lived markets carry volume from before the window. Daily and weekly series are close to a true two-week figure.

| Category | Markets settled | Contracts | Share |
|---|---|---|---|
| Sports | 415,999 | 8.69B | 47.9% |
| Crypto | 837,113 | 8.27B | 45.6% |
| Commodities | 107,054 | 722M | 4.0% |
| Financials | 93,632 | 157M | 0.9% |
| Elections | 9,480 | 154M | 0.9% |
| Entertainment | 3,580 | 43.9M | 0.2% |
| Climate and Weather | 18,602 | 42.5M | 0.2% |
| Economics | 5,430 | 22.8M | 0.1% |
| Politics | 994 | 18.7M | 0.1% |
| Science and Technology | 1,274 | 7.6M | <0.1% |
| Mentions | 402 | 2.0M | <0.1% |

Series used by the shortlist:

| Series | Markets settled | Contracts | Per day | Hypothesis |
|---|---|---|---|---|
| KXRAIN | 519 | 13.5M | 964k | H13 |
| KXAAAGASD | 238 | 9.41M | 672k | H14 |
| KXAAAGASW | 47 | 4.25M | 303k | H14/H13 |
| KXAAAGASM | 29 | 3.04M | 217k | H14 |
| KXHIGHNY | 84 | 2.14M | 153k | H13 |
| KXYTVIEWSW | 488 | 1.09M | 78k | H13 |
| KXHORMUZWEEKLY | 28 | 1.07M | 76k | H19 |
| KXBABELMANDEBWEEKLY | 24 | 718k | 51k | H19 |
| KXSUEZWEEKLY | 18 | 675k | 48k | H19 |
| KXU3 | 14 | 425k | 30k | H11 |
| KXPAYROLLS | 19 | 417k | 30k | H11 |
| KXTSAW | 42 | 49k | 3.5k | H13 |
| KXJOBLESSCLAIMS | 22 | 42k | 3.0k | H11/H13 |
| KXTSAD | 186 | 30k | 2.1k | H13 |
| KXEIACRUDEW | 24 | 16k | 1.1k | H13 |
| All Mentions (28 series) | 402 | 2.02M | 144k | H12 |

What changes after the correction:

- Commodities is the third-largest category on a two-week basis (4% of contracts), not the near-empty category the Sunday snapshot showed, because futures are shut at weekends. Almost all of it is 15-minute up/down markets: KXGOLD15M (437M contracts), KXWTI15M (111M), KXSILVER15M (86M), KXNATGAS15M, KXCOPPER15M. They settle on a single Pyth one-minute candle close, not a 60-second average like Kalshi's bitcoin markets (rules from the API, 6 Dec). Mechanically they resemble Polymarket's single-print crypto markets, where H1 was killed, so the Polymarket kill is likely to carry over here. Still, they are a second, larger H1 sample, and the recorder could log them cheaply.
- Mention markets trade about 144k contracts a day once weekday earnings calls are included. Half of that is one series (KXNVDAMENTION, 989k contracts). Capacity for H12 is real but concentrated.
- The PortWatch strait series (Hormuz, Bab el-Mandeb, Suez) traded about 2.5M contracts in two weeks, which makes H19 bigger than the Sunday numbers suggested.
- TSA, EIA crude and jobless claims are thin: a few thousand contracts a day. They are good H13 tests of whether prices lag public data, but there is no capacity to trade. Weather (KXRAIN, KXHIGHNY and the city temperature series) is where H13 could be traded.
- AAA and diesel price series trade 1.3M contracts a day between them, so H14 would have capacity if the lag is real.
