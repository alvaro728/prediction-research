# H2 re-run: bid/ask quotes, event-clustered interval

6 December 2026. Read-only. No orders.

H2 says a contract priced under 10 cents settles YES less often than that price. The kill rule is that the gap is smaller than the fee plus half the spread. This note replaces the hourly candle's closing bid and ask with the bid and ask on the bar, and it resamples events rather than rows.

**The event-clustered interval does not support an edge.** Selling the longshot at the observed bid nets **+1.65 cents** per contract. The 95% interval is **−3.21 to +3.79 cents**.

## What was compared

A December workbench run, on hourly candles from the live tier, reported a gap of 1.65 cents, a NO-side fee of 0.14 cents, a half-spread of 0.61 cents, and a net of about **+0.90 cents**. The half-spread was the hourly bar's closing bid and ask. The suspicion was that this close understated the spread.

The repo's 7-day trade sample is a different design: trades capped near expiry, and a half-spread of 2.0 cents taken from a snapshot of open markets. On that accounting the gap (1.97 cents) sat inside the cost (2.22 cents).

This re-run keeps the workbench's decision window, 24 to 72 hours before close, and prices the same question off the quotes.

## Sample

Live tier, every settled non-combo market from the historical cutoff (7 October 2026) through the scan on 6 December 2026. The scan reached the end of the cursor: 6,051,592 markets. From those, the 100 highest-volume markets in each category with a life of at least 36 hours and volume of at least 100. Hourly candles screened that list. One-minute candles were then pulled for up to 30 markets per category that had traded under 10 cents in the window (280 markets).

The headline rows are the one-minute bars in that window whose trade price and bid are both under 10 cents and whose book is two-sided. That is 243 markets, **160 events**, **72.9 million contracts**. Closes on the kept markets run from 6 October to 6 December 2026.

Historical candles before the cutoff do return a bid and ask. They are not missing. A cap of the top series in each category, 60 markets, produced a one-minute subset of 25 markets, **7 events**, 192 thousand contracts, with closes from 1 February 2025 to 6 October 2026. That is not the full archive.

## Result

A taker who sells YES hits the bid. The spread is already in that price, so the cost left to subtract is the NO-side taker fee (direct-member centicent rounding, 100-contract lot, `prlib/fees.py`).

| | Point | 95% interval (events) |
|---|---|---|
| Bid | 3.88c | |
| Settled YES | 1.97c | |
| Gap (bid − YES) | +1.91c | −2.99 to +4.09 |
| NO taker fee | 0.26c | |
| **Net** | **+1.65c** | **−3.21 to +3.79** |

The interval covers losses larger than the point estimate. H2 does not clear its kill rule on this book.

The same minutes, priced at the trade mean and charged half the quoted spread, are almost the same number. The open and the close of the minute, averaged, are a half-spread of **0.20 cents**. The net is +1.71 cents, interval −3.12 to +3.78. Using only the minute's closing quote, the half-spread is 0.21 cents. Using the wider of the open and the close, it is 0.23 cents. The hourly bar's closing quote, on the hourly pull, is 0.19 cents (net +1.70 cents, interval −5.21 to +4.26).

So the hourly close did **not** understate the inside spread on this book. The liquid hours are a tight market, about 0.4 cents wide, tighter than the workbench's 0.61 cent half-spread and much tighter than the 2 cent snapshot median. The +0.90 cent figure is not an artifact of reading only the close of a wide bar. What removes the claim is the event interval, not a fatter quote.

Whole-cent fee rounding changes the fee from 0.26 to 0.28 cents. The interval still covers zero. About 4.5% of sub-10c one-minute volume had no two-sided quote and is excluded from the net. No series in the headline rows uses a flat fee.

## Where the point estimate comes from

Elections are **83.5%** of the contracts. The volume-weighted net on the other categories is **−8.56 cents** (12.0 million contracts). Four election events — balance of power, House control, the LA mayor's race, and the Alaska Senate race — are **63%** of all contracts in the headline.

| Category | Net | 95% interval | Events | Contracts |
|---|---|---|---|---|
| Elections | +3.67c | +2.28 to +4.79 | 22 | 60.9M |
| Entertainment | +1.88c | −1.54 to +2.57 | 16 | 3.9M |
| Economics | +0.87c | −9.75 to +4.84 | 14 | 3.5M |
| Financials | −45.67c | −66.91 to +2.33 | 9 | 2.1M |
| Politics | −22.16c | −54.46 to +3.18 | 20 | 0.9M |
| Mentions | +1.67c | +1.28 to +2.10 | 17 | 0.8M |
| All others | | intervals cover zero or one event | | under 0.8M each |

Elections is the only large slice whose interval sits above zero. That slice was not pre-registered, four events are most of its weight, and the candlestick has no size at the bid. It is not a passed H2. The category split is why the pooled interval is wide: resampling events sometimes keeps those four races and sometimes keeps Financials and Politics, which lose.

The historical cap (7 events) has a net of +1.77 cents at the bid, interval +1.08 to +2.67, and a half-spread of 0.65 cents on the trade-mean version. Seven events do not confirm the live result, and 31% of its sub-10c volume had no two-sided book.

## What was verified

- `python3 research/h2_rerun.py --out research/h2_spread_results.json --per-category 100 --minute-per-category 30 --minute-cap 500 --historical-cap 150 --historical-per-category 10`
- `python3 -m pytest -q` — 63 passed, including `tests/test_h2_spread.py` (a tight close is not the bar's only quote; a zero bid is not a 1 cent spread; the interval resamples events, so copying rows does not shrink it).
- On 300 bars, the hourly candle's closing bid and ask matched the one-minute candle that ends at the same timestamp, with difference 0.
- The live scan exhausted the cursor (6,052 pages). Historical candlestick requests returned bid/ask OHLC. Error counts on the pulls were 0.

## What is still open

- The candle has the inside quote, not the size behind it. Historical depth is not in this API. A 0.20 cent half-spread is the top of book on the most heavily traded markets. Paying the spread at size would make the net worse, which does not create an edge the interval already withholds.
- The historical tier was capped at 60 markets and 7 events with a one-minute quote. The full 2025 archive was not priced.
- The last 24 hours before close are excluded on purpose. The 7-day sample's near-expiry trades are a different window.
- This is a taker sale at the bid. Resting orders are H3.
- The kept markets are the liquid end of each category (top 100 by volume). A less liquid book would show a wider spread. That cuts against an edge, not for one.
