"""Report generators. `blind_report` holds counts only; `unblinded_report` quotes the registered metric and kill rule."""
from __future__ import annotations

import json

import pandas as pd

from .config import HOLDOUT_START, KILL_WORDING, PREREG
from .stats import Interval

KILL_RULE = ("the 95% event-clustered lower bound on NO maker P&L after fees is 0 or less on the trades-only holdout "
             "with trade-through fills (kill); pass requires positive net P&L on the prospective live order-book arm; "
             "also killed if removing the best 10c YES-price bucket leaves net P&L at or below 0, or if any single "
             "event accounts for more than 50% of P&L")


def _c(x) -> str:
    return "n/a" if x is None or x != x else f"{x:+.2f}c"


def _ci(t: tuple) -> str:
    return f"{_c(t[0])} to {_c(t[1])}"


def blind_report(meta: dict, fills: pd.DataFrame) -> str:
    """Quote availability and fill counts. No settlement value, no P&L."""
    st = fills["status"].value_counts().to_dict()
    placed = st.get("placed_filled", 0) + st.get("placed_unfilled", 0)
    ev = fills.groupby("event_ticker")["status"].apply(lambda s: (s == "placed_filled").any())
    lines = [f"# H12 stage 1, blind pass (no outcomes, no P&L)", "", f"Pre-registration: {PREREG}.",
             f"Universe hash `{meta.get('universe_hash')}`, code `{meta.get('git_sha')}`, window end {meta.get('window_end')}.", "",
             "| Status | Markets |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in sorted(st.items())]
    had_quote = int(fills["status"].isin(["placed_filled", "placed_unfilled", "out_of_band"]).sum())
    lines += ["", f"- F1 (placed / every market in the settled universe, A11): {placed}/{len(fills)} = {placed / max(len(fills), 1):.3f}",
              f"- In-band share among markets that had a quote: {placed}/{had_quote} = {placed / had_quote if had_quote else float('nan'):.3f}",
              f"- F2 (filled / placed): {st.get('placed_filled', 0)}/{placed} = {st.get('placed_filled', 0) / max(placed, 1):.3f}",
              f"- Events with at least one fill: {int(ev.sum())} of {len(ev)}",
              f"- Median proxy-quote age: {fills['entry_age_s'].median():.0f} s; trades tied at entry: {int(fills['ties_at_entry'].sum())}"]
    if "sensitivity_status" in fills.columns:
        n4 = int((fills["sensitivity_status"] == "placed_filled").sum())
        lines.append(f"- 4h cutoff sensitivity fills (earliest close minus 4 hours; does not decide the kill): {n4}")
    return "\n".join(lines) + "\n"


def md_table(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    rows = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    rows += ["| " + " | ".join(str(round(v, 3)) if isinstance(v, float) else str(v) for v in r) + " |" for r in df.itertuples(index=False)]
    return "\n".join(rows)


def _share(x) -> str:
    return "n/a" if x is None else format(x, ".1%")


def _row(name: str, iv: Interval) -> str:
    return f"| {name} | {iv.clusters} | {int(iv.contracts)} | {_c(iv.mean_c)} | {_ci(iv.ci95_c)} | {_ci(iv.ci90_c)} | {iv.se_cr1_c:.2f}c | {iv.note} |"


def unblinded_report(meta: dict, headline: Interval, sens: dict[str, Interval], conc: dict, ver: dict,
                     dq: dict, by_family: pd.DataFrame, by_month: pd.DataFrame, blind: dict,
                     cutoff_4h: Interval | None = None, direct_fee: Interval | None = None,
                     tie_shuffle: Interval | None = None) -> str:
    L = ["# H12 stage 1 result (trades-only retrospective holdout, arm R)", "",
         f"Pre-registration: {PREREG}. Code `{meta.get('git_sha')}`, config hash `{meta.get('config_hash')}`, "
         f"universe hash `{meta.get('universe_hash')}`, window end {meta.get('window_end')}, lock tag time {meta.get('lock_time')}.", "",
         "Registered kill rule, quoted unchanged:", "", f"> {KILL_RULE}", "",
         f"## Verdict: **{ver['code']}**" + (f", {KILL_WORDING}" if ver["code"] == "KILLED" else ""), "",
         ver["text"] if ver["code"] != "KILLED" else "A stage 1 failure is conclusive. Smaller edges are not excluded.", "",
         ("- 95% lower bound is not above 0 (fewer than 2 filled events). This counts as a kill."
          if ver["code"] == "INSUFFICIENT" else
          f"- 95% lower bound clause fires: {ver['lb_clause']} (lower bound {_c(ver['lower95_c'])})"),
         f"- Concentration clause fires: {ver['concentration_clause']}", "",
         "Stage 1 can only kill. It cannot pass H12; stage 2 (live book) is the only pass.", "",
         "## Primary metric: mean net P&L per filled contract", "",
         "| Clustering | Clusters | Contracts | Mean | 95% interval | 90% interval | CR1 SE | Note |", "|---|---|---|---|---|---|---|---|",
         _row("event (headline)", headline)] + [_row(k, v) for k, v in sens.items()]
    L += ["", "The decision interval is the 95% event-clustered interval on filled events (A3, A6). "
          "The every-settled-event row counts an event with no order or fill as zero P&L and does not decide. "
          "The 90% column is not used.",
          f"Calendar-week clustering uses `{meta.get('week_basis')}` (A4 primary is the event date). "
          f"Weeks: {', '.join(meta.get('weeks') or []) or 'none'}."]
    if cutoff_4h is not None:
        L += ["", "## 4h cutoff sensitivity (does not decide the kill)", "",
              "Fills stop at the event's earliest settled `close_time` minus 4 hours. Entry is unchanged. "
              "This interval is reported only. The stage-1 kill uses the minus 2 hour cutoff.", "",
              "| Clustering | Clusters | Contracts | Mean | 95% interval | 90% interval | CR1 SE | Note |",
              "|---|---|---|---|---|---|---|---|",
              _row("event, earliest close minus 4h", cutoff_4h)]
    if direct_fee is not None:
        L += ["", "## Maker-fee rounding (A5)", "",
              "The deciding fee rounds up to the cent. Direct-member rounding is reported and does not decide. "
              f"Direct-member mean {_c(direct_fee.mean_c)} (95% {_ci(direct_fee.ci95_c)})."]
    core = [headline, *[v for k, v in sens.items() if k != "every settled event"]]
    wide = max(core, key=lambda i: i.ci95_c[1] - i.ci95_c[0])
    L += ["", f"Widest 95% interval among the three clusterings: {_ci(wide.ci95_c)}.", "",
          "## Concentration (section 8)", ""]
    if conc.get("evaluated"):
        L += [f"- Best bucket {conc['best_bucket']}; mean after removing it {_c(conc['loo_mean_c'])} on {conc['loo_contracts']} contracts"
              + (" (undefined: no contracts left, treated as firing)" if conc.get("loo_undefined") else ""),
              f"- Largest event {conc['top_event']} holds {conc['top_event_share']:.1%} of dollar P&L (limit 50%)"]
    else:
        L += [f"- {conc['reason']}"]
    L += ["", "| Bucket | Contracts | P&L ($) | Share |", "|---|---|---|---|"]
    L += [f"| {b['bucket']} | {b['contracts']} | {b['pnl_dollars']:.2f} | {_share(b['share'])} |"
          for b in conc["buckets"]]
    L += ["", "## Fillability and data quality", "",
          f"- F1 (yes/no orders / every settled market, A11): {blind.get('F1_orders', '')}/{blind.get('F1_universe', '')} = {blind['F1']:.3f}",
          f"- F2 (yes/no fills / yes/no orders): {blind.get('F2_fills', '')}/{blind.get('F2_orders', '')} = {blind['F2']:.3f}",
          f"- F4 P&L per yes/no order: {_c(dq['F4_c'])}",
          f"- Void markets: {blind.get('void', 0)}. Scalar markets: {blind.get('scalar', 0)}. "
          "They are not orders, fills, or part of the F2 denominator.",
          f"- Dropped after the join (result not yes/no or missing): {dq['dropped']} markets {json.dumps(dq['dropped_by_result'])}",
          f"- S1 (mid edge) and S5 (taker comparison) are not computable in arm R: there is no historical bid or ask, so the "
          "quote is the last trade and spread capture is not observable.", "",
          "## Holdout split", "",
          f"The dev/holdout boundary stays {HOLDOUT_START.isoformat()}. "
          f"Observed `/historical/cutoff`: `{meta.get('observed_historical_cutoff')}`. The split was not changed.",
          "",
          "## Embedded date codes", ""]
    notes = meta.get("date_code_handling") or []
    if notes:
        L += [f"- `{n['ticker']}`: {n['handled']}"
              + (f" as {n['event_date']} (span `{n['span']}`)" if n.get("event_date") else f" ({n.get('reason')})")
              + f", suffix `{n['suffix']}`" for n in notes]
    else:
        L += ["None. A suffix that is exactly one YYMONDD is not listed."]
    ties = meta.get("tie_sensitivity_markets")
    if tie_shuffle is None:
        tie_line = "Seed-7 shuffle interval was not computed."
    else:
        tie_line = (f"Seed-7 shuffle theta {_c(tie_shuffle.mean_c)}, 95% lower bound {_c(tie_shuffle.ci95_c[0])}. "
                    "Reported only; it does not decide the kill.")
    L += ["", "## Same-timestamp tie order", "",
          "The kill uses `trade_id` order (A10). The seed-7 shuffle starts from ascending `trade_id`. "
          "The differs flag is set only when that shuffle changes whether an order is placed, whether it fills, "
          f"or the fill price. A quote change on an order that stays unfilled does not count. Markets flagged: {ties}.",
          tie_line,
          "",
          "## S2 exploratory splits (not for keep or kill)", "",
          "By series family (A8 default: `EARNINGS` in the ticker, otherwise other; heuristic, not fit from P&L):", "",
          md_table(by_family), "", "By month of entry:", "", md_table(by_month), ""]
    return "\n".join(L)
