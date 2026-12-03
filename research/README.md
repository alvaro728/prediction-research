# Research tables

- `hypotheses.csv` is the hypothesis database (workstream 6): one row per idea, with its source, its test and its kill rule. It holds H1 to H8 from the plan plus seven open slots. Each kill rule is written before its test runs, and a killed idea stays killed until new data arrives.
- `market_survey.csv` is the market survey (workstream 3): 20 rows each. Tag every contract with one mechanism: `longshot`, `logic_conflict`, `settlement_rule`, `data_lag` or `near_expiry_yield`. A contract that only "looks mispriced", with no mechanism behind it, is a forecast and does not belong here.
- `data_sources.md` is the data inventory (workstream 4).

The scanner's daily snapshot (`data/snapshots/`) has every open market's price, spread, volume and close time, so survey rows can be filled from it: `python -m scanner.scan snapshot`.

If the shared doc space becomes a Google Sheet, treat the sheet as the master copy and export back here before each gate so the repo keeps a dated record.
