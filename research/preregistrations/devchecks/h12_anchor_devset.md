# H12 A1: entry-anchor evidence from the dev set

Run 7 December 2026 on the dev set only: Kalshi `Mentions` markets in the `/historical` tier, so settled before the 7 October 2026 cutoff. H12.md section 2 lets the dev set be inspected freely. No holdout R or P market was read. Outcomes were used only to drop void and scalar markets, never to group or compare. Script: `h12_anchor_devset.py` in this folder.

This note does not change section 4. The anchor choice stays with Alvaro, and the lock still needs Hugo's approval.

## Numbers

Up to 3 pages per series, 502 series: 2,280 events and 39,639 markets, after dropping `DURATION` markets and non-yes/no results.

| Check | Result |
|---|---|
| Markets closing more than 10 minutes before their event's latest close | 19.4% |
| Events with a full `YYMONDD` code | 1,377 of 2,280 (903 have none) |
| Coded events with every close inside [code date 00:00 ET, +30 h] | 50% |
| Coded events whose latest close is before the code date | 461 (34%) |
| Within-event close spread, p50 / p75 / p90 / p95 / p99 | 0.06 / 0.88 / 10.0 / 13.4 / 53.9 hours |
| Events with spread over 1 h / 6 h / 24 h | 24.4% / 17.1% / 1.8% |

Rules text on events with a spread over 6 hours is mostly sports-broadcast commentary ("play by play or color commentator says ... as part of X vs Y"). Events with a spread of 1 hour or less are mostly earnings calls, press briefings and single speeches.

## What it means for the three options

1. **The market's own `close_time` (current section 4 text).** It is outcome-dependent: a word that is said closes its market early, and the dev set has the same effect the research lead found on `da0ca67` (19% of markets more than 10 minutes early here). A YES market therefore gets an earlier entry and an earlier fill cutoff than a NO market in the same event. That is a look-ahead and should not be the stage-1 anchor.
2. **The ticker date code at a fixed clock (for example entry at noon ET the day before).** Not usable. In 34% of dated events the latest close falls before the code date, and only half have every close inside the code date plus 30 hours. Some codes are deadlines, not the day of the appearance.
3. **The event's latest market close.** All markets in an event share it, so a market's own outcome cannot move its own anchor. It is outcome-dependent only when every market in the event resolves YES early, which is rare. It can lag the end of the appearance when settlement is reviewed (the long-spread sports events), which only moves entry earlier and is not a look-ahead.

## Recommendation (for Alvaro to accept or change)

- **Entry, stage 1:** the event's latest market close minus 25 hours, for every market in the event.
- **Fill cutoff, stage 1:** the event's *earliest* market close minus 2 hours, applied to every market in the event. The earliest close is when the first word was said or the appearance ended, so the cutoff falls before any live trading. With option 3 alone, a three-hour broadcast would have a cutoff inside the event.
- **Sensitivity, reported, not decisive:** cutoff at the earliest close minus 4 hours.
- **Stage 2 stays as written:** scheduled start from investor relations, then Nasdaq.

Both anchors are event-level, so markets in one event are treated alike. That is also the unit of the clustered interval.
