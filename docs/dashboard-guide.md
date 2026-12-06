# Prediction Research Dashboard: A Plain-English Guide

The overview is rebuilt from the repo by `dashboard/export_data.py`. It lists hypotheses H1–H19 and the 6 December 2026 audit (`research/hypothesis_audit.md`). Chips on that tab repeat the audit's own wording, or the first clause of the CSV status when the audit has no before/after row. They are not a new keep or kill.

The H1, H2·H3, and H4·H5 sections below still describe those charts. H1's 472-window block stays in the snapshot when the gitignored full pull is not in the checkout. The committed scanner snapshot is 3 December 2026. GitHub Actions scan logs are not in the repo, so the dashboard does not show a separate "latest GitHub run".

## The short version

We are testing whether there are repeatable ways to make money on Kalshi after fees. We wrote down five ideas (H1 to H5), plus a "kill rule" for each: a pre-agreed result that means we drop the idea. The dashboard shows how each idea is doing so far.

Where things stand after the first round of tests:

| Idea | In one line | Result so far | What it means |
|---|---|---|---|
| H1 | Buy the near-certain side in the last minute of 15-minute crypto markets | Slight loss, −0.59¢ per contract | Audit: open. The Polymarket kill transfers weakly. The 500-window Kalshi recorder test is the one that decides it. |
| H2 | Cheap "longshot" contracts (under 10¢) win less often than their price says | Mispriced by 1.97¢, but trading costs are 2.22¢ | Audit: dead as a taker trade. The bias on this sample is smaller than the cost of trading it. |
| H3 | Be the patient seller against longshot buyers | +2.05¢ per contract | Audit: fragile. The number is trade-based and ignores fills a resting quote would miss. |
| H4 | A full set of outcomes sometimes costs under $1 in total | $0 of real opportunity | Audit: likely dead. One daily snapshot is not enough to call the kill. |
| H5 | Linked price thresholds sometimes contradict each other | 1 case, worth $0 | Audit: likely dead, with the same scanner caveat. Cross-date checks are still not built. |

Important: every result is from a small first sample (a "smoke test"). None of them is a final verdict. Gate 1 is 20 December 2026. Gate 2 is 3 January 2027, and the README still defines that gate as a keep-or-kill call on H1 to H5. H6–H19 are on the overview register. H6–H11 have an audit row. H12–H19 were added on 6 December and are not started, except where the CSV says otherwise (H15 is a feasibility check, H16 is engineering-heavy, H18 says to start recording before 9 December).

## Key words

You need these to read the dashboard.

- **Contract**: A bet that pays $1 if something happens (YES) and $0 if it doesn't. A NO contract pays $1 if it doesn't happen.
- **Price = probability**: A YES contract at 30¢ means the market thinks there is roughly a 30% chance.
- **Settlement**: When the event is decided and contracts pay $1 or $0.
- **Ask / bid**: The ask is the cheapest price someone will sell at. The bid is the highest price someone will buy at.
- **Spread**: The gap between the bid and the ask. **Half-spread** is half of that gap. It is roughly what you give up by trading right away instead of waiting.
- **Order book**: The list of all waiting buy and sell orders at each price.
- **Taker**: Someone who trades immediately against an order that is already waiting. Takers always pay a fee.
- **Maker**: Someone who posts an order and waits for a taker to hit it. Makers only pay a fee on some markets.
- **Fee**: Kalshi charges takers about 0.07 × price × (1 − price) per contract, rounded up to the cent ([Kalshi fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf), [rounding rules](https://docs.kalshi.com/getting_started/fee_rounding)). The fee is largest near 50¢ and small near 0¢ or 100¢.
- **Break-even**: How often you must win to not lose money after the fee.
- **Edge**: Expected profit per contract after costs. Positive edge is the goal.
- **P&L**: Profit and loss.
- **Window**: One 15-minute crypto market, like "Will Bitcoin be above $X at 2:15 PM?"
- **Calibration**: Whether prices match reality. If 10¢ contracts win 10% of the time, the market is well calibrated.
- **Longshot**: A cheap, unlikely contract, here under 10¢.
- **95% CI (confidence interval)**: The range the true answer probably falls in, given how much data we have. If the range includes zero, we can't yet tell a gain from a loss. Narrow range means more certainty. Wide range means we need more data.
- **Kill rule**: The result, agreed in advance, that means we drop the idea. Writing it down first stops us from moving the goalposts later.
- **Adverse selection**: When your order gets filled mostly at the moments it is about to lose, because better-informed traders pick you off.
- **Smoke test**: A quick first run on a small sample to see if an idea is worth the full test.

## How the dashboard is laid out

Five tabs across the top. The moon or sun icon at the top right switches between dark and light mode. "Repo" opens the GitHub project (private, so you need to be signed in as alvaro728).

Each tab follows the same pattern. Headline numbers sit in small boxes at the top, charts are in the middle and detailed tables are at the bottom. Coloured labels ("chips") give a quick status:

- Green: passing or done
- Amber: promising but not proven, or in progress
- Red: failing the kill rule
- Grey: not enough data yet

## Tab 1: Overview

The project at a glance.

**Top row of boxes**

- **Gate 1, 20 Dec (days left)**: The first checkpoint. By then the groundwork must be finished: mechanics note, market survey, data inventory, literature notes, hypothesis list and the recorder running.
- **Gate 2, 3 Jan (days left)**: The deadline to test H1 to H5 against their kill rules and keep or drop each one.
- **H1 recorder windows (13 of 500)**: The live recorder has captured 13 crypto windows. The kill rule needs 500.
- **Hypotheses written (19 of 19)**: The register is H1–H19, read from `research/hypotheses.csv`. The plan's minimum was 15. There are no empty slots.
- **Market survey rows (40 of 40)**: Filled from the 6 December snapshot. `docs/project-status.md` says the same.

**H1–H5 smoke tests**: One card per idea. Each card shows the headline number and a chip whose words come from the 6 December audit. The charts are explained in the tabs below. **H6–H19** sit in the next panel, with the audit chip or the CSV's opening clause, and no invented metric.

**Workstreams**: The seven tasks from the research plan, with their owners.

| # | Task | Owner | Status |
|---|---|---|---|
| 1 | Workspace repo | Hugo | Done |
| 2 | Mechanics note (fees, rounding, settlement) | Alvaro | Done |
| 3 | Market survey | Both | Done, 40 of 40 |
| 4 | Data inventory | Alvaro | Done |
| 5 | Literature notes | Both | 11 notes started, 0 checked against the actual papers |
| 6 | Hypothesis database | Both | 19 of 19 written (H1–H19) |
| 7 | Scanner and recorder | Hugo | Built; recorder needs a computer that stays on |

**Hypothesis register**: H1–H19 with the kill rule under each, a chip, and the CSV status note behind "Status note from the CSV". There is no open-slot list while every row has a hypothesis.

The same tab also quotes the audit table, the market-discovery shortlist (H13 and H12 first), the open items from `docs/project-status.md`, and the approved roadmap's dispositions. The roadmap says those dispositions do not select the next strategy. Where the roadmap and the audit use different words, both are shown and neither is rewritten.

**What to take from this tab**: The register and the survey are written. The recorder is still far short of 500 windows. Before Gate 1 the audit asks for H11 and H12 pre-registrations, 48 hours of scanner `watch`, the H18 recording, and Hugo's read-only key.

## Tab 2: H1 Final minute

**The idea**: Bitcoin, Ethereum and Solana each have markets that settle every 15 minutes. In the last minute, one side is often nearly certain, priced at 90¢ to 99¢. Maybe it is still slightly too cheap, so buying it is a small but reliable profit.

**Why it is hard**: At 99¢ you win 1¢ but can lose 99¢. One surprise wipes out about 100 wins. The "wins per loss" column on the Fees tab shows this: at 99¢ you need about 107 wins for every loss just to break even.

**Top boxes**

- **472 BTC windows**: Bitcoin 15-minute markets that closed between 28 November and 3 December.
- **1.6M final-minute trades** (362 million contracts): All trades in those windows.
- **−0.59¢ per contract**: Average result of buying the 90¢-plus side in the final minute, after fees. The range is −1.74¢ to +0.35¢, so it is slightly negative or roughly zero.
- **11 windows with a losing favourite**: Out of 287 windows where someone bought at 90¢ or more, the "sure thing" lost 11 times.

**Chart: Taker P&L by price paid**: Each bar is a price range. Bars below zero lost money. The thin vertical lines are the confidence ranges. All the 90¢ to 99¢ ranges are negative or flat. Only the 99 to 99.5¢ range is slightly positive (+0.43¢), and its range touches zero.

**Chart: Taker P&L by day**: The first four days were positive. 2 and 3 December were both about −2¢, driven by 5 and 3 losing windows. This shows how a few reversals decide everything.

**Table: Final-minute taker buys at 90¢+**: The same numbers in detail. The first six rows split by price and the last three by time left. The one bright spot is **last 10 seconds: +0.71¢, no losses**, with a range of +0.34¢ to +1.21¢ that stays above zero. But it is only 37 windows, which is far too few to rely on.

Note: these are trades other people made at prices they chose. They show what happened, not how much we could have bought.

**Chart: Recorder, model fair value vs cost to buy**: This is from our own live recorder, which watches the order book every second. The blue line is what our model thinks the leading side is worth. The amber line is what it would actually cost to buy 100 contracts, including the fee. When blue is above amber, there is edge. The window shown is the best of the 13 (Ethereum, 2:15 PM).

**Panel: Recorder kill-rule check**

- **13 of 500 windows**: Far from enough. With three coins and four windows an hour, 500 windows is about 42 hours of continuous running.
- **2 with 1¢+ net edge (15%)**: The kill rule needs at least 5% of windows to show edge. 15% would pass, but 13 windows is too few to trust.
- **0 paper trades lost**, **mean paper P&L +5.04¢**: Based on only 2 paper trades.
- **Proxy miss, median $0.13**: The free version of the recorder estimates the official settlement price from Coinbase and Kraken. This shows how far off that estimate is. With a read-only Kalshi API key, the recorder can use Kalshi's own index feed instead ([Kalshi WebSocket docs](https://docs.kalshi.com/websockets/cfbenchmarks-value)).

**Table: Recorded windows**: Each row is one window, with the best price of the leading side at 60, 30 and 10 seconds before close. A dash means no sellers were left on that side. That is common near the end because the book empties out.

**Verdict**: Undecided, leaning negative for a simple buyer. The only open question is whether the last few seconds hold a real, buyable edge. That needs the recorder running continuously.

## Tab 3: H2·H3 Calibration

Two related ideas about cheap contracts.

**Top boxes**

- **1,245 settled markets** across 940 series from the last 7 days, with 317.8k trades.
- **1.97¢ under-10¢ mispricing**: Longshots are overpriced by about 2¢ on average.
- **+2.05¢ maker on NO vs longshots**: What patient sellers earned against longshot buyers.

**Chart: Calibration**: The most important chart in the project.

- Horizontal axis: the price a contract traded at.
- Vertical axis: how often it actually settled YES.
- Dashed line: perfect calibration, where price equals reality.
- Dots below the line: overpriced, because they won less often than their price implied.
- Dots above the line: underpriced.

Cheap contracts sit below the line. Under 10¢, contracts traded at 3.26¢ on average but won only 1.29% of the time. Expensive contracts (80¢ and up) sit slightly above it, meaning favourites win a bit more than their price says. This is the well-known "favourite-longshot bias". The dot at 40 to 50¢ is far above the line, but its error bar is huge, so ignore it.

**Panel: H2 kill check**

- **Mispricing (blue bar)**: 1.97¢, with a range of 0.77¢ to 2.82¢.
- **Cost to trade it (red + amber bar)**: 2.22¢. That is the fee on the NO side (0.22¢) plus the typical half-spread (2.00¢).
- The mispricing bar is shorter than the cost bar, so the bias exists but you can't profit from it by taking. **Status: inside costs (failing).**

**Table: Under-10¢ YES by category**: The same test, one category at a time. "Clears" means the low end of the mispricing range beats that category's cost.

- **No**: Sports, Elections, Politics, Climate and Weather, Entertainment.
- **Yes on paper**: Financials and Economics. Treat with caution: almost none of their longshots settled YES in this sample, which makes the range look artificially narrow.
- **Too few**: Categories with under 30 markets. There is not enough data to say.

**Chart: H3, maker P&L by taker price**: H3 flips the question around. If takers overpay for longshots, the person on the other side (the maker) should profit. Each bar shows maker profit per contract by price range. Makers gained in the cheap ranges. The tall bar at 50 to 60¢ is driven by a few big markets, so don't read much into it.

**Table: Maker on NO vs YES longshots**: Maker profit by category. Most categories are positive. Sports, the biggest, ranges from +0.1¢ to +3.2¢, so it is only just above zero.

**Verdict**

- **H2**: Dead as a taker trade on this sample. The bias is real but smaller than the cost of taking it. The 6 December audit kept that call and asked for the full 2025–26 pull, bucketed by event time.
- **H3**: Fragile. The trade-based figure is +2.05¢ per contract (range +0.82¢ to +2.98¢), and it still holds when the same sample is resampled by event or series. It assumes every resting order fills. The audit says the Kalshi number is probably overstated until the fill simulation exists.

The ranges come from resampling the data 2,000 times with a fixed random seed, so the dashboard, the notebooks and the hypothesis file all show the same figures.

## Tab 4: H4·H5 Scanner

**The ideas**

- **H4**: In an event with several outcomes where exactly one must happen (for example "Who wins the primary?"), buying one of every outcome guarantees $1. If the full set costs less than $1 after fees, the difference is free money. The reverse also works: buying NO on every outcome.
- **H5**: Linked thresholds must stay in order. "Bitcoin above $100k" can't be more likely than "Bitcoin above $95k". If prices break that order, there is a riskless trade.

**Top boxes**

- **166,345 open markets** in 19,519 events were checked. 88,232 (53%) had both buyers and sellers.
- **2 riskless flags**, worth $0 at the best available price.
- **130 conditional flags**, which only work if the outcome list really covers every possibility.
- **Committed snapshot**: the date and market count of the snapshot file in `data/snapshots/`. The daily GitHub Action uploads its output as an artifact and does not commit it, so there is no separate run-duration figure on the dashboard.

**Chart: Markets by category**: Where the markets are. Sports dominates, followed by Elections and Financials.

**Table: Riskless flags**: The two true flags. Each is worth $0.00 because only a tiny fraction of a set (0.01 and 0.17 sets) was available at those prices. They are real but too small to trade.

**Table: Largest conditional flags (H4B)**: These look huge, such as $43,952 on "What will be the 51st state in Trump's term?". They are not free money. Most are open-ended questions where "none of these" is a real possibility. The total being under $1 is simply the market's price for "none of the listed outcomes". Always read the market rules before treating one as an opportunity.

**Verdict**: The 6 December audit calls both likely dead, and says a once-a-day snapshot cannot show that violations lasting 10 or more seconds are rare. The kill rule still needs at least five opportunities a week worth $50 or more that last 10 or more seconds. Run `scanner.scan watch --every 60` for 48 hours before calling either one.

## Tab 5: Fees & papers

**Chart: Fee per contract by price**: The amber curve is the taker fee and the blue curve is the maker fee (only on certain series). Both peak at 50¢ (about 1.75¢ for a taker) and shrink toward 0¢ and 100¢ ([Kalshi fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf)).

**Table: Break-even for 100 contracts**: For a given price, it shows the fee on 100 contracts, the win rate needed to break even and how many wins you need per loss. Two rows per price because rounding differs slightly depending on how you access Kalshi ([rounding rules](https://docs.kalshi.com/getting_started/fee_rounding)). Example: at 90¢ the fee is $0.63 per 100, you must win 90.63% of the time and you need about 10 wins for every loss.

**Table: Fee type by series**: Which markets charge which fees.

- The 15-minute crypto markets (H1) charge takers only. Makers pay nothing.
- Economic data markets (CPI, Fed, payrolls, unemployment, GDP) and major sports also charge makers. That matters for H3 and H7.
- "Combo" markets (KXMVE) charge double and are excluded from the research.

**Table: Literature notes**: The 11 research papers the plan relies on. Each has a summary note, but all are marked "Seeded": the notes were drafted from the plan and nobody has yet checked them against the actual paper. Checking them is a Gate 1 task.

## How to use the data

### Reading any result

Ask four questions every time:

1. **Is it after costs?** Every P&L figure here already includes fees. The H2 test also subtracts the spread.
2. **Does the range cross zero?** If yes, we can't tell gain from loss yet.
3. **How big is the sample?** Under about 100 windows or markets, treat any result as a hint, not evidence. The kill rules set the real sample sizes (for example, 500 windows for H1).
4. **Could we actually have traded it?** Historical trades show what other people did. They don't prove we could have bought the same amount at the same price.

### Turning it into decisions

| Idea | Next step | Who |
|---|---|---|
| H1 | Run the recorder nonstop on an always-on computer until it reaches 500 windows. Add a read-only Kalshi key so it uses the official index. Focus on the last 10 seconds. | Alvaro |
| H2 | Re-run on the full 2025 to 2026 history instead of 7 days. If it still fails, drop it as a taking strategy. | Alvaro |
| H3 | Build the resting-order simulation and check whether fills cluster before bad moves. This is the most promising lead. | Alvaro |
| H4, H5 | Run the scanner in watch mode at 60-second intervals for 48 hours before calling the kill. | Hugo |
| H6–H19 | Read the audit row or the CSV status on the overview. H12 and H13 are the discovery note's recommended next experiments. H11 and H12 need a written pre-registration before they are run. | See the CSV |
| Gate 1 | 20 December 2026. The survey and H1–H19 are written. Still open: paper checks, the recorder, the 48-hour watch, and the items in `docs/project-status.md`. | Both |

### Ground rules

- **Don't trade on these numbers.** They are smoke tests. A positive result is a reason to test properly, not to put money in.
- **Don't change a kill rule after seeing the data.** If a rule seems wrong, write down why and agree on the change before the next test.
- **Look for what kills the idea, not what saves it.** One bad day (like 2 and 3 December for H1) can erase weeks of small wins.

### Refreshing the dashboard

The dashboard is a snapshot, not live. Kalshi's API blocks requests made from other websites' pages, so the numbers are computed in the repo and baked in. After new data pulls or recorder runs:

```bash
python3 dashboard/export_data.py
cd dashboard && npm ci && npm run build
```

Then redeploy the built folder (`dashboard/dist/public`).

### Where the raw data lives

All of it is in the repo ([GitHub: prediction-research](https://github.com/alvaro728/prediction-research), private).

- `research/hypotheses.csv`: the hypothesis list, kill rules and status notes
- `research/market_survey.csv`: the survey to fill in
- `research/data_sources.md`: what data exists and how to get it
- `notebooks/`: the analysis behind H1, H2 and H3, with charts
- `data/samples/`: small committed samples. Full pulls are stored locally and kept out of Git because of their size.
- `data/flags/`: scanner results by day
- `papers/`: the literature notes
