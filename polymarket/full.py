"""All-hypothesis pass on Polymarket Jan-Feb 2026 (see research/polymarket_all_hypotheses.md).

  python -m polymarket.full h1 h8 h11 h4 h5 h9 h10 h6

Each test writes data/polymarket/derived/full/<h>.json. Bootstraps resample whole
markets (or windows / city-days where stated), n = 2000, seed 7, as everywhere else.
Inputs come from polymarket.build (longshots/) and polymarket.build_full
(updown/, weather/, sample/, bars/).
"""
from __future__ import annotations

import json
import re
import sys

import numpy as np
import polars as pl

from . import hf
from .analyze import N_BOOT, SEED, boot, scan
from .fees import CRYPTO

D = hf.ROOT / "data/polymarket"
OUT = D / "derived/full"
START, END = "2026-01-01", "2026-02-28"
UTC = "UTC"


def files(kind):
    return [str(D / f"{kind}/{d}.parquet") for d in hf.days(START, END) if (D / f"{kind}/{d}.parquet").exists()]


def markets():
    return pl.read_parquet(hf.download("markets.parquet")).with_columns(pl.col("market_id").cast(pl.Utf8))


def save(name, res):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float)[:6000])


def summarise(g: pl.DataFrame, value="v", weight="w", cluster="cluster", min_clusters=30) -> dict:
    """g has one row per fill group with summed value*weight and weight; clustered bootstrap."""
    c = g.group_by(cluster).agg(pl.col(value).sum(), pl.col(weight).sum()).sort(cluster)  # fixed order so seed 7 reproduces
    W = float(c[weight].sum())
    out = {"clusters": c.height, "contracts": W, "mean_c": 100 * float(c[value].sum()) / W if W else float("nan")}
    if c.height >= min_clusters:
        out["ci_c"] = boot(c[value].to_numpy(), c[weight].to_numpy())
    else:
        out["note"] = f"under {min_clusters} clusters"
    return out


# ---------------------------------------------------------------- H1
WIN = re.compile(r"(\d{1,2})(?::(\d{2}))?([AP]M)-(\d{1,2})(?::(\d{2}))?([AP]M) ET")


def _mins(h, m, ap):
    h = int(h) % 12 + (12 if ap == "PM" else 0)
    return h * 60 + int(m or 0)


def window_minutes(q: str) -> int | None:
    m = WIN.search(q or "")
    if not m:
        return 60 if re.search(r", \d{1,2}(AM|PM) ET", q or "") else None
    a, b = _mins(*m.group(1, 2, 3)), _mins(*m.group(4, 5, 6))
    return (b - a) % 1440


def updown_markets():
    mk = markets().filter(pl.col("question").str.contains("Up or Down") & (pl.col("category") == "Crypto"))
    return mk.with_columns(
        coin=pl.col("question").str.extract(r"^(.*?) Up or Down"),
        win=pl.col("question").map_elements(window_minutes, return_dtype=pl.Int64),
    ).select("market_id", "question", "coin", "win", "expiration_time", "close_time")


def taker_view(lf):
    tb = pl.col("tb0")
    return lf.with_columns(tp=pl.when(tb).then(pl.col("p0")).otherwise(1 - pl.col("p0")),
                           tw=pl.when(tb).then(pl.col("won0")).otherwise(1 - pl.col("won0")))


def crypto_fee(tp, ts, win):
    on = ((win == 15) & (ts >= pl.datetime(2026, 1, 5, time_zone=UTC))) | ((win == 5) & (ts >= pl.datetime(2026, 2, 12, time_zone=UTC)))
    return pl.when(on).then(tp * CRYPTO[0] * (tp * (1 - tp)).pow(CRYPTO[1])).otherwise(0.0)


def h1():
    um = updown_markets().lazy()
    lf = taker_view(pl.scan_parquet(files("updown")).join(um, on="market_id", how="inner"))
    secs = (pl.col("expiration_time") - pl.col("timestamp")).dt.total_seconds()
    lf = lf.with_columns(secs=secs, fee=crypto_fee(pl.col("tp"), pl.col("timestamp"), pl.col("win")))
    lf = lf.with_columns(pnl=pl.col("tw") - pl.col("tp") - pl.col("fee"))
    hi = lf.filter((pl.col("tp") >= 0.90) & (pl.col("tp") < 1))
    w = pl.col("quantity")
    keys = ["market_id", "coin", "win"]
    seg = pl.when(pl.col("secs") <= 0).then(pl.lit("after window end"))\
        .when(pl.col("secs") <= 10).then(pl.lit("last 10s")).when(pl.col("secs") <= 60).then(pl.lit("10-60s"))\
        .when(pl.col("secs") <= 300).then(pl.lit("1-5 min")).otherwise(pl.lit("earlier"))
    band = pl.when(pl.col("tp") < 0.95).then(pl.lit("90-95c")).otherwise(pl.lit("95-99.9c"))
    g = (hi.with_columns(seg=seg, band=band)
         .group_by(keys + ["seg", "band"])
         .agg(v=(pl.col("pnl") * w).sum(), w=w.sum(), n=pl.len(), lose=((1 - pl.col("tw")) * w).sum(), fee=(pl.col("fee") * w).sum())
         .collect(engine="streaming").rename({"market_id": "cluster"}))
    res = {"definition": "taker buys at 90c+ in crypto Up/Down windows; pnl = won - price - taker fee; clustered by window",
           "windows_by_length": updown_markets().group_by("win").len().sort("win").to_dicts()}
    last = g.filter(pl.col("seg").is_in(["last 10s", "10-60s"]))
    for wn in [15, 5, 60]:
        s = last.filter(pl.col("win") == wn)
        if not s.height:
            continue
        r = {"final_60s": summarise(s), "loss_rate": float(s["lose"].sum() / s["w"].sum()),
             "fee_c": 100 * float(s["fee"].sum() / s["w"].sum()),
             "last_10s": summarise(s.filter(pl.col("seg") == "last 10s")),
             "10_60s": summarise(s.filter(pl.col("seg") == "10-60s")),
             "by_band": {b: summarise(s.filter(pl.col("band") == b)) for b in ["90-95c", "95-99.9c"]},
             "by_coin": {c: summarise(s.filter(pl.col("coin") == c)) for c in sorted(s["coin"].unique().to_list())}}
        res[f"{wn}min"] = r
    s = g.filter(pl.col("win") == 15)
    res["15min_by_time_left"] = {k: summarise(s.filter(pl.col("seg") == k)) for k in ["earlier", "1-5 min", "10-60s", "last 10s", "after window end"]}
    btc = last.filter((pl.col("win") == 15) & (pl.col("coin") == "Bitcoin"))
    res["kalshi_comparison"] = {"kalshi_btc15_final60_c": -0.59, "kalshi_ci": [-1.74, 0.35], "kalshi_last10_c": 0.71,
                                "polymarket_btc15_final60": summarise(btc),
                                "polymarket_btc15_last10": summarise(btc.filter(pl.col("seg") == "last 10s"))}
    save("h1", res)


# ---------------------------------------------------------------- H8
def h8():
    """Takers buying the 95-99.9c side (cheap side under 5c): return on capital by time to expiry."""
    t, _ = scan(START, END)
    years = (pl.col("expiration_time") - pl.col("timestamp")).dt.total_seconds() / (365 * 86400)
    hours = years * 365 * 24
    lf = (t.filter(~pl.col("taker_bought_cheap") & (pl.col("c") <= 0.05) & pl.col("expiration_time").is_not_null())
          .with_columns(years=years.clip(lower_bound=1 / (365 * 86400)),
                        hold=pl.when(hours < 0).then(pl.lit("a past expiry")).when(hours < 1).then(pl.lit("b <1h"))
                        .when(hours < 24).then(pl.lit("c 1-24h")).when(hours < 168).then(pl.lit("d 1-7d"))
                        .when(hours < 720).then(pl.lit("e 7-30d")).otherwise(pl.lit("f 30d+")),
                        band=pl.when(pl.col("c") < 0.01).then(pl.lit("99-99.9c")).when(pl.col("c") < 0.03)
                        .then(pl.lit("97-99c")).otherwise(pl.lit("95-97c"))))
    w = pl.col("quantity")
    g = (lf.group_by("market_id", "category", "hold", "band")
         .agg(pnl=(pl.col("taker_pnl") * w).sum(), cost=(pl.col("tp") * w).sum(), w=w.sum(),
              cap_years=(pl.col("tp") * w * pl.col("years")).sum(), lose=(pl.col("cw") * w).sum())
         .collect(engine="streaming").rename({"market_id": "cluster"}))

    def one(s):
        r = summarise(s.rename({"pnl": "v"}))
        r["loss_rate"] = float(s["lose"].sum() / s["w"].sum())
        r["avg_price_c"] = 100 * float(s["cost"].sum() / s["w"].sum())
        r["return_on_cost_pct"] = 100 * float(s["pnl"].sum() / s["cost"].sum())
        cy = float(s["cap_years"].sum())
        r["annualised_pct_simple"] = 100 * float(s["pnl"].sum()) / cy if cy > 0 else None
        r["break_even_loss_rate"] = 1 - float(s["cost"].sum() / s["w"].sum())
        return r
    res = {"definition": "taker buys of the 95-99.9c side; pnl = won - price - fee per contract; "
                         "annualised = sum pnl / sum(price * years to expiration_time), simple, clustered by market",
           "all": one(g), "by_hold": {k: one(g.filter(pl.col("hold") == k)) for k in sorted(g["hold"].unique())},
           "by_band": {k: one(g.filter(pl.col("band") == k)) for k in sorted(g["band"].unique())},
           "by_category": {k: one(g.filter(pl.col("category") == k)) for k in sorted(g["category"].unique())}}
    save("h8", res)


# ---------------------------------------------------------------- H11
def finance_types():
    q = pl.col("question")
    kind = (pl.when(q.str.contains("Up or Down")).then(pl.lit("up/down"))
            .when(q.str.contains(r"close at \$|close at <|close at >|between \$")).then(pl.lit("range"))
            .when(q.str.contains(r"reach \$|hit \$|\(LOW\)|\(HIGH\)| reach | dip ")).then(pl.lit("touch"))
            .when(q.str.contains(r"above|over \$|below|settle over|settle under")).then(pl.lit("above/below strike"))
            .when(q.str.contains(r"(?i)earnings")).then(pl.lit("earnings"))
            .when(q.str.contains(r"(?i)unemployment|CPI|inflation|Fed |Federal Reserve|interest rate|GDP|payroll|jobs")).then(pl.lit("macro/Fed"))
            .otherwise(pl.lit("other")))
    under = (pl.when(q.str.contains(r"USD/|EUR/|/USD|GBP|JPY|CAD")).then(pl.lit("FX"))
             .when(q.str.contains(r"S&P|SPX|Dow|DJI|Nasdaq|NDX|Russell|SPY|QQQ")).then(pl.lit("index"))
             .when(q.str.contains(r"Gold|Silver|Oil|\(GC\)|\(SI\)|\(CL\)|Crude|Natural Gas")).then(pl.lit("commodity"))
             .when(q.str.contains(r"\([A-Z]{1,5}\)|Palantir|Microsoft|Apple|Tesla|NVIDIA|Amazon|Google|Meta|Netflix")).then(pl.lit("single stock"))
             .otherwise(pl.lit("other")))
    return markets().filter(pl.col("category") == "Finance").select("market_id", kind=kind, under=under)


def h11():
    t, _ = scan(START, END)
    ft = finance_types().lazy()
    lf = t.filter(pl.col("category") == "Finance").join(ft, on="market_id", how="left")
    w = pl.col("quantity")
    g = (lf.group_by("market_id", "kind", "under", "month", "taker_bought_cheap", "price_band")
         .agg(maker=(pl.col("maker_pnl") * w).sum(), gap=(pl.col("gap") * w).sum(), w=w.sum())
         .collect(engine="streaming").rename({"market_id": "cluster"}))
    sells = g.filter(pl.col("taker_bought_cheap"))

    def pair(s_sell, s_all):
        return {"maker_sells_cheap": summarise(s_sell.rename({"maker": "v"})),
                "h2_gap": summarise(s_all.rename({"gap": "v"}))}
    res = {"definition": "Finance longshots (cheap side < 10c). maker = maker selling the cheap side; gap = price - payout rate",
           "all": pair(sells, g)}
    for key in ["kind", "under", "month", "price_band"]:
        res["by_" + key] = {k: pair(sells.filter(pl.col(key) == k), g.filter(pl.col(key) == k))
                            for k in sorted(g[key].drop_nulls().unique())}
    save("h11", res)


# ---------------------------------------------------------------- H4 / H5
def yes_markets():
    """Yes/No markets with their event, question and settled result (won = Yes paid)."""
    pr = (pl.read_parquet(hf.download("predictions.parquet"))
          .filter((pl.col("outcome_idx") == 0) & (pl.col("outcome") == "Yes"))
          .select(pl.col("market_id").cast(pl.Utf8), won=pl.col("winner").cast(pl.Float64)))
    return markets().select("market_id", "event_id", "question", "category", "expiration_time").join(pr, on="market_id")


def bars_wide():
    """One row per (market, minute): yes_ask, no_ask proxies and the size traded at that price."""
    b = pl.scan_parquet(files("bars"))
    y = b.filter(pl.col("tb0")).select("market_id", "minute", yes_ask="ask", yes_q="q_at_ask")
    n = b.filter(~pl.col("tb0")).select("market_id", "minute", no_ask="ask", no_q="q_at_ask")
    return y, n


def runs(df, keys):
    """Count separate episodes: consecutive flagged minutes for the same key count once."""
    if not df.height:
        return 0
    d = df.sort(keys + ["minute"]).with_columns(
        new=(pl.col("minute").diff().over(keys) != pl.duration(minutes=1)).fill_null(True))
    return int(d["new"].sum())


def weekly(df, profit_col, min_usd):
    big = df.filter(pl.col(profit_col) >= min_usd) if min_usd else df
    return big.height / (59 / 7)


def h4():
    ym = yes_markets()
    ev = ym.group_by("event_id").agg(n=pl.len(), resolved=pl.col("won").is_not_null().all(), yes=pl.col("won").sum(),
                                     weather=pl.col("question").first().str.contains("highest temperature"),
                                     cat=pl.col("category").first())
    me = ev.filter((pl.col("n") >= 3) & pl.col("resolved") & (pl.col("yes") == 1))
    legs = ym.join(me.select("event_id", "n", "weather", "cat"), on="event_id").select("market_id", "event_id", "n", "weather", "cat")
    y, n = bars_wide()
    res = {"definition": "Mutually exclusive sets identified ex post: 3+ Yes/No markets in an event, all settled, exactly one Yes. "
                         "Ask proxy = lowest price a taker paid for that side within the minute (not an executable quote).",
           "events": me.height, "events_weather": int(me["weather"].sum())}
    for side, lf, qcol, target in [("yes", y, "yes_q", "1"), ("no", n, "no_q", "n-1")]:
        a = lf.join(legs.lazy(), on="market_id")
        ask = side + "_ask"
        g = (a.group_by("event_id", "minute")
             .agg(k=pl.len(), n=pl.col("n").first(), s=pl.col(ask).sum(), depth=pl.col(qcol).min(),
                  weather=pl.col("weather").first(), cat=pl.col("cat").first())
             .filter(pl.col("k") == pl.col("n")).collect(engine="streaming"))
        bound = 1.0 if side == "yes" else (g["n"] - 1).cast(pl.Float64)
        g = g.with_columns(edge=pl.lit(bound) - pl.col("s") if side == "yes" else (pl.col("n") - 1) - pl.col("s"))
        g = g.with_columns(profit=pl.col("edge") * pl.col("depth"))
        v = g.filter(pl.col("edge") > 0)
        v1 = v.filter(pl.col("edge") >= 0.01)
        res[side] = {"target": target, "event_minutes_all_legs_traded": g.height,
                     "events_with_any_full_minute": g["event_id"].n_unique(),
                     "violations": v.height, "violations_1c_plus": v1.height,
                     "episodes_1c_plus": runs(v1, ["event_id"]),
                     "violations_1c_and_50usd_per_week": weekly(v1, "profit", 50),
                     "profit_usd_sum_at_traded_depth": float(v1["profit"].sum()),
                     "median_sum": float(g["s"].median()) if g.height else None,
                     "by_category": v1.group_by("cat").agg(pl.len(), profit=pl.col("profit").sum()).sort("len", descending=True).to_dicts(),
                     "weather_only": {"event_minutes": int(g["weather"].sum()), "violations_1c_plus": int(v1["weather"].sum())},
                     "top": v1.sort("profit", descending=True).head(5).with_columns(pl.col("minute").cast(pl.Utf8)).to_dicts()}
    save("h4", res)


STRIKE = re.compile(r"(?:above|over|greater than|at least) \$?([0-9][0-9,]*\.?[0-9]*)([kKmMbB]?)(?![A-Za-z])")
UNIT = {"": 1, "k": 1e3, "m": 1e6, "b": 1e9}


def strike(q):
    m = STRIKE.search(q or "")
    if not m or "between" in q or " or " in q.split("above")[-1][:6]:
        return None
    v = float(m.group(1).replace(",", "").rstrip("."))
    return v * UNIT[m.group(2).lower()]


def h5():
    ym = yes_markets().with_columns(k=pl.col("question").map_elements(strike, return_dtype=pl.Float64)).drop_nulls("k")
    # keep events whose ladders have 2+ strikes
    ev = ym.group_by("event_id").agg(nk=pl.col("k").n_unique(), n=pl.len())
    ym = ym.join(ev.filter((pl.col("nk") >= 2) & (pl.col("nk") == pl.col("n"))), on="event_id")
    # parsing check: settled Yes results must not increase with the strike
    mono = (ym.filter(pl.col("won").is_not_null()).sort("event_id", "k")
            .group_by("event_id", maintain_order=True).agg(ok=(pl.col("won").diff().fill_null(0) <= 0).all()))
    bad = mono.filter(~pl.col("ok"))["event_id"]
    ym = ym.filter(~pl.col("event_id").is_in(bad.implode()))
    legs = ym.select("market_id", "event_id", "k", "category").lazy()
    y, n = bars_wide()
    w = (y.join(n, on=["market_id", "minute"], how="full", coalesce=True).join(legs, on="market_id")
         .collect(engine="streaming"))
    # for each lower strike: buy Yes at k_lo and No at the cheapest higher strike; pays at least $1
    w = w.sort("event_id", "minute", "k")
    w = w.with_columns(no_hi=pl.col("no_ask").reverse().cum_min().reverse().shift(-1).over("event_id", "minute"),
                       no_hi_q=pl.col("no_q").shift(-1).over("event_id", "minute"))
    # violation check using the immediately higher strike's No (exact leg) and the cheapest higher No (best leg)
    w = w.with_columns(no_next=pl.col("no_ask").shift(-1).over("event_id", "minute"))
    p = w.filter(pl.col("yes_ask").is_not_null() & pl.col("no_next").is_not_null()).with_columns(
        edge=1 - pl.col("yes_ask") - pl.col("no_next"), depth=pl.min_horizontal("yes_q", "no_hi_q"))
    p = p.with_columns(profit=pl.col("edge") * pl.col("depth"))
    v1 = p.filter(pl.col("edge") >= 0.01)
    floor = v1.filter((pl.col("yes_ask") <= 0.002) | (pl.col("no_next") <= 0.002))
    # simple ordering check on prices alone: Yes(k_hi) traded above Yes(k_lo) in the same minute
    y2 = w.filter(pl.col("yes_ask").is_not_null()).with_columns(nxt=pl.col("yes_ask").shift(-1).over("event_id", "minute"))
    inv = y2.filter(pl.col("nxt").is_not_null())
    res = {"events_dropped_non_monotone_results": bad.len(),
           "definition": "Strike ladders ('above $K' markets in one event). Violation: Yes ask(lower K) + No ask(next higher K) < $1 "
                         "within the same minute, using lowest traded taker prices as ask proxies.",
           "events": ym["event_id"].n_unique(), "markets": ym.height,
           "pairs_checked_event_minutes": p.height, "violations_any": int((p["edge"] > 0).sum()),
           "violations_1c_plus": v1.height, "violations_with_a_leg_at_0.2c_or_less": floor.height,
           "episodes_1c_plus": runs(v1, ["event_id", "k"]),
           "violations_1c_and_50usd_per_week": weekly(v1, "profit", 50),
           "profit_usd_sum_at_traded_depth": float(v1["profit"].sum()),
           "price_inversions_share": float((inv["nxt"] > inv["yes_ask"] + 0.01).mean()) if inv.height else None,
           "by_category": v1.group_by("category").agg(pl.len(), profit=pl.col("profit").sum()).sort("len", descending=True).to_dicts(),
           "top": v1.sort("profit", descending=True).head(5).with_columns(pl.col("minute").cast(pl.Utf8))
           .select("event_id", "minute", "k", "yes_ask", "no_next", "edge", "depth", "profit").to_dicts(),
           "sample_questions": ym.sample(8, seed=SEED)["question"].to_list()}
    save("h5", res)


# ---------------------------------------------------------------- H9
def quote_sim(f: pl.DataFrame, d: float, stale_h: int = 3, lo: float = 0.05, hi: float = 0.95, every: str = "1h") -> pl.DataFrame:
    """Hourly two-sided quote around the previous traded hour's VWAP (outcome-0 price).

    Each hour we rest one contract: a bid for outcome 0 at fv - d and a bid for outcome 1 at
    (1 - fv) - d (an offer on outcome 0 at fv + d). A quote fills only if some taker trades
    strictly through it in that hour. Fills are held to settlement (no exit, no inventory cap).
    """
    f = f.with_columns(hour=pl.col("timestamp").dt.truncate(every))
    h = (f.group_by("market_id", "hour")
         .agg(vwap=(pl.col("p0") * pl.col("quantity")).sum() / pl.col("quantity").sum(),
              min_sell=pl.col("p0").filter(~pl.col("tb0")).min(), max_buy=pl.col("p0").filter(pl.col("tb0")).max(),
              won0=pl.col("won0").first(), category=pl.col("category").first())
         .sort("market_id", "hour"))
    h = h.with_columns(fv=pl.col("vwap").shift(1).over("market_id"), fv_hour=pl.col("hour").shift(1).over("market_id"))
    h = h.filter(pl.col("fv").is_not_null() & ((pl.col("hour") - pl.col("fv_hour")) <= pl.duration(hours=stale_h))
                 & pl.col("fv").is_between(lo, hi))
    fv = (pl.col("fv") * 100).round() / 100
    h = h.with_columns(bid=fv - d, ask=fv + d)
    h = h.with_columns(bid_fill=(pl.col("min_sell") < pl.col("bid")).fill_null(False),
                       ask_fill=(pl.col("max_buy") > pl.col("ask")).fill_null(False))
    return h.with_columns(
        pnl=pl.when(pl.col("bid_fill")).then(pl.col("won0") - pl.col("bid")).otherwise(0.0)
        + pl.when(pl.col("ask_fill")).then(pl.col("ask") - pl.col("won0")).otherwise(0.0),
        filled=pl.col("bid_fill").cast(pl.Int32) + pl.col("ask_fill").cast(pl.Int32),
        paired=pl.col("bid_fill") & pl.col("ask_fill"))


def h9():
    cat = markets().select("market_id", "category")
    f = (pl.scan_parquet(files("sample")).join(cat.lazy(), on="market_id", how="left")
         .filter(pl.col("won0").is_not_null()).collect())
    res = {"definition": "1-in-25 hash sample of markets (not crypto Up/Down, not weather). Hourly 1-contract bids on both sides "
                         "around the previous traded hour's VWAP, fills only on trade-through, held to settlement. "
                         "Makers paid no fees on Polymarket in Jan-Feb 2026; rebates ignored. Clustered by market.",
           "sample_markets": f["market_id"].n_unique(), "sample_fills": f.height}
    for d in [0.01, 0.02, 0.03, 0.05]:
        h = quote_sim(f, d)
        g = h.group_by("market_id", "category").agg(v=pl.col("pnl").sum(), w=pl.col("filled").sum(),
                                                       paired=pl.col("paired").sum(), quoted=pl.len()).filter(pl.col("w") > 0)
        g = g.rename({"market_id": "cluster"})
        paired = h.filter(pl.col("paired"))
        single = h.filter(pl.col("filled") == 1)
        r = {"per_filled_contract": summarise(g), "quoted_market_hours": int(g["quoted"].sum()),
             "fills": int(g["w"].sum()), "share_of_fills_paired": float(2 * g["paired"].sum() / g["w"].sum()),
             "paired_pnl_per_set_c": 100 * float(paired["pnl"].mean()) if paired.height else None,
             "unpaired_pnl_per_fill_c": 100 * float(single["pnl"].mean()) if single.height else None,
             "by_category": {c: summarise(g.filter(pl.col("category") == c)) for c in sorted(g["category"].drop_nulls().unique())}}
        res[f"offset_{int(d * 100)}c"] = r
    for every in ["5m"]:
        for d in [0.01, 0.02, 0.03]:
            h = quote_sim(f, d, every=every)
            g = (h.group_by("market_id").agg(v=pl.col("pnl").sum(), w=pl.col("filled").sum(), paired=pl.col("paired").sum())
                 .filter(pl.col("w") > 0).rename({"market_id": "cluster"}))
            res[f"requote_{every}_offset_{int(d * 100)}c"] = {"per_filled_contract": summarise(g), "fills": int(g["w"].sum()),
                                                             "share_of_fills_paired": float(2 * g["paired"].sum() / g["w"].sum())}
            ns = h.filter(pl.col("category") != "Sports").group_by("market_id").agg(v=pl.col("pnl").sum(), w=pl.col("filled").sum())
            res[f"requote_{every}_offset_{int(d * 100)}c"]["excluding_sports"] = summarise(ns.filter(pl.col("w") > 0).rename({"market_id": "cluster"}))
    save("h9", res)


# ---------------------------------------------------------------- H10
# Settlement stations from pollywetter.com/stations (checked 4 Dec 2026); coordinates are the airports.
STATIONS = {
    "New York City": ("KLGA", 40.7769, -73.8740, "America/New_York"), "Atlanta": ("KATL", 33.6407, -84.4277, "America/New_York"),
    "Toronto": ("CYYZ", 43.6777, -79.6248, "America/Toronto"), "Dallas": ("KDAL", 32.8471, -96.8518, "America/Chicago"),
    "Buenos Aires": ("SAEZ", -34.8222, -58.5358, "America/Argentina/Buenos_Aires"), "London": ("EGLC", 51.5048, 0.0495, "Europe/London"),
    "Seoul": ("RKSI", 37.4602, 126.4407, "Asia/Seoul"), "Seattle": ("KSEA", 47.4502, -122.3088, "America/Los_Angeles"),
    "Miami": ("KMIA", 25.7959, -80.2870, "America/New_York"), "Wellington": ("NZWN", -41.3272, 174.8053, "Pacific/Auckland"),
    "Chicago": ("KORD", 41.9742, -87.9073, "America/Chicago"), "Ankara": ("LTAC", 40.1281, 32.9951, "Europe/Istanbul"),
    "Paris": ("LFPB", 48.9694, 2.4414, "Europe/Paris"), "Sao Paulo": ("SBGR", -23.4356, -46.4731, "America/Sao_Paulo"),
}
BUCKET = re.compile(r"be (?:between )?(-?\d+)(?:-(-?\d+))?°([CF])( or below| or higher)?")
MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                       "September", "October", "November", "December"], 1)}


def parse_weather(q):
    m = BUCKET.search(q)
    city = re.search(r"highest temperature in (.+?) be", q)
    day = re.search(r" on (\w+) (\d{1,2})\?", q)
    if not (m and city and day and day.group(1) in MONTHS):
        return None
    a = int(m.group(1)); b = int(m.group(2)) if m.group(2) else a
    lo, hi = a - 0.5, b + 0.5
    if m.group(4) == " or below":
        lo = -1e9
    elif m.group(4) == " or higher":
        hi = 1e9
    return {"city": city.group(1), "unit": m.group(3), "lo": lo, "hi": hi,
            "date": f"2026-{MONTHS[day.group(1)]:02d}-{int(day.group(2)):02d}"}


def forecasts(lead=1):
    import datetime as dt
    import urllib.request
    cache = D / "weather"
    cache.mkdir(parents=True, exist_ok=True)
    rows = []
    for city, (icao, lat, lon, tz) in STATIONS.items():
        unit = "fahrenheit" if icao.startswith("K") else "celsius"
        p = cache / f"{icao}.json"
        if not p.exists():
            url = (f"https://previous-runs-api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
                   f"&hourly=temperature_2m,temperature_2m_previous_day1,temperature_2m_previous_day2"
                   f"&start_date=2025-12-31&end_date=2026-03-01&timezone={tz}&temperature_unit={unit}")
            p.write_bytes(urllib.request.urlopen(url, timeout=60).read())
        h = json.loads(p.read_text())["hourly"]
        df = pl.DataFrame({"t": h["time"], "f": h[f"temperature_2m_previous_day{lead}"], "now": h["temperature_2m"]})
        df = df.with_columns(date=pl.col("t").str.slice(0, 10)).group_by("date").agg(fc=pl.col("f").max(), model_now=pl.col("now").max())
        rows.append(df.with_columns(city=pl.lit(city), tz=pl.lit(tz)))
    return pl.concat(rows)


def h10(lead=1, half_spread=0.01, thresholds=(0.03, 0.05, 0.10)):
    from math import erf, sqrt
    wm = markets().filter(pl.col("category") == "Weather").select("market_id", "question")
    parsed = [dict(market_id=r[0], **p) for r in wm.iter_rows() if (p := parse_weather(r[1]))]
    bk = pl.DataFrame(parsed).filter(pl.col("city").is_in(list(STATIONS)) & (pl.col("date") >= "2026-01-01") & (pl.col("date") <= "2026-02-28"))
    fills = pl.scan_parquet(files("weather")).filter(pl.col("market_id").is_in(bk["market_id"].implode())).collect()
    won = fills.group_by("market_id").agg(won=pl.col("won0").first())
    bk = bk.join(won, on="market_id")
    # snapshot: VWAP of the Yes price over the 3 hours before local midnight starting the target day
    tz = {c: v[3] for c, v in STATIONS.items()}
    snaps = []
    for (city,), g in bk.group_by(["city"]):
        f = fills.join(g.select("market_id", "date"), on="market_id").with_columns(
            local=pl.col("timestamp").dt.convert_time_zone(tz[city]))
        f = f.with_columns(cut=pl.col("date").str.to_datetime("%Y-%m-%d").dt.replace_time_zone(tz[city]))
        f = f.filter((pl.col("local") < pl.col("cut")) & (pl.col("local") >= pl.col("cut") - pl.duration(hours=3)))
        snaps.append(f.group_by("market_id").agg(price=(pl.col("p0") * pl.col("quantity")).sum() / pl.col("quantity").sum(),
                                                 snap_q=pl.col("quantity").sum()))
    bk = bk.join(pl.concat(snaps), on="market_id", how="left")
    fc = forecasts(lead)
    bk = bk.join(fc, on=["city", "date"], how="left")
    # realised value from the winning bucket (tails: one unit beyond the boundary)
    win = bk.filter(pl.col("won") == 1).with_columns(
        real=pl.when(pl.col("lo") < -1e8).then(pl.col("hi") - 1).when(pl.col("hi") > 1e8).then(pl.col("lo") + 1)
        .otherwise((pl.col("lo") + pl.col("hi")) / 2)).select("city", "date", "real", "unit")
    days = win.join(fc, on=["city", "date"]).with_columns(r=pl.col("real") - pl.col("fc"))
    train = days.filter(pl.col("date") < "2026-02-01")
    sig = train.group_by("unit").agg(sigma=pl.col("r").std(), bias_u=pl.col("r").mean())
    cb = train.group_by("city").agg(bias_c=pl.col("r").mean(), n_jan=pl.len())
    bk = (bk.join(sig, on="unit", how="left").join(cb, on="city", how="left")
          .with_columns(mu=pl.col("fc") + pl.when(pl.col("n_jan") >= 8).then(pl.col("bias_c")).otherwise(pl.col("bias_u"))))
    Phi = lambda x: 0.5 * (1 + erf(x / sqrt(2)))
    bk = bk.with_columns(model=pl.struct("lo", "hi", "mu", "sigma").map_elements(
        lambda s: None if s["mu"] is None or s["sigma"] is None else Phi((s["hi"] - s["mu"]) / s["sigma"]) - Phi((s["lo"] - s["mu"]) / s["sigma"]),
        return_dtype=pl.Float64))
    test = bk.filter((pl.col("date") >= "2026-02-01") & pl.col("price").is_not_null() & pl.col("model").is_not_null())
    test = test.with_columns(cityday=pl.col("city") + " " + pl.col("date"),
                             model=pl.col("model").clip(0.001, 0.999))
    test = test.with_columns(d_brier=(pl.col("model") - pl.col("won")) ** 2 - (pl.col("price") - pl.col("won")) ** 2)
    cd = test.group_by("cityday").agg(v=pl.col("d_brier").sum(), w=pl.len())
    res = {"definition": f"Day-ahead Open-Meteo forecast (previous_day{lead}, best-match model) of the station daily max; "
                         "Normal error with bias and sigma fitted on January winning buckets, tested on February against the "
                         "market VWAP in the 3 hours before local midnight. Brier difference < 0 means the model beats the market. "
                         f"Trades pay half-spread {half_spread * 100:.0f}c; weather markets were fee-free.",
           "stations_source": "https://pollywetter.com/stations",
           "fit": {"sigma_by_unit": sig.to_dicts(), "jan_city_days": train.height,
                   "forecast_error_mae_by_unit": days.group_by("unit").agg(mae=pl.col("r").abs().mean(), n=pl.len()).to_dicts()},
           "test_city_days": cd.height, "test_bucket_markets": test.height,
           "brier_diff_x100_per_bucket_model_minus_market": summarise(cd.rename({"cityday": "cluster"})),
           "brier_model": float(((test["model"] - test["won"]) ** 2).mean()),
           "brier_market": float(((test["price"] - test["won"]) ** 2).mean()),
           "market_price_sum_per_cityday_median": float(test.group_by("cityday").agg(s=pl.col("price").sum())["s"].median())}
    for th in thresholds:
        yes = test.filter(pl.col("model") > pl.col("price") + half_spread + th).with_columns(
            v=pl.col("won") - pl.col("price") - half_spread)
        no = test.filter(pl.col("model") < pl.col("price") - half_spread - th).with_columns(
            v=(1 - pl.col("won")) - (1 - pl.col("price")) - half_spread)
        tr = pl.concat([yes, no]).with_columns(w=pl.lit(1.0))
        r = summarise(tr.rename({"cityday": "cluster"}).select("cluster", "v", "w"))
        r.update(trades=tr.height, yes_trades=yes.height, no_trades=no.height,
                 by_city={c: round(100 * float(s["v"].mean()), 2) for (c,), s in tr.group_by(["city"])})
        res[f"trade_edge_over_{int(th * 100)}c"] = r
    bk.write_parquet(D / "derived/full/h10_buckets.parquet")
    save(f"h10" if lead == 1 else f"h10_lead{lead}", res)


def h10_lead2():
    h10(lead=2)


# ---------------------------------------------------------------- H6
MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


def kalshi_ticker(end_utc):
    """KXBTC15M ticker for a window ending at end_utc (Jan-Feb 2026 is EST, UTC-5)."""
    import datetime as dt
    et = end_utc - dt.timedelta(hours=5)
    return f"KXBTC15M-{et:%y}{MON[et.month - 1]}{et:%d%H%M}-{et:%M}"


def kalshi_window(k, ticker):
    cache = D / "kalshi_h6"
    cache.mkdir(parents=True, exist_ok=True)
    p = cache / f"{ticker}.json"
    if p.exists():
        return json.loads(p.read_text())
    try:
        m = k.get(f"/historical/markets/{ticker}")
        m = m.get("market", m)
    except Exception as e:  # noqa: BLE001
        out = {"ticker": ticker, "error": str(e)[:200]}
        p.write_text(json.dumps(out))
        return out
    tr = [{"ts": t["created_time"], "yes": float(t["yes_price_dollars"]), "no": float(t["no_price_dollars"]),
           "side": t["taker_side"], "q": float(t["count_fp"])} for t in k.historical_trades(ticker=ticker, limit=1000)]
    out = {"ticker": ticker, "result": m.get("result"), "strike": m.get("floor_strike"), "settle": m.get("expiration_value"),
           "close_time": m.get("close_time"), "trades": tr}
    p.write_text(json.dumps(out))
    return out


def h6(n_windows=200):
    import datetime as dt
    sys.path.insert(0, str(hf.ROOT))
    from prlib.fees import fee_per_contract
    from prlib.kalshi import Kalshi
    um = updown_markets().filter((pl.col("coin") == "Bitcoin") & (pl.col("win") == 15)
                                 & (pl.col("expiration_time") >= pl.datetime(2026, 1, 6, time_zone=UTC))
                                 & (pl.col("expiration_time") < pl.datetime(2026, 3, 1, time_zone=UTC)))
    sample = um.sample(n_windows, seed=SEED)
    k = Kalshi()
    rows, venues = [], []
    for mid, end in sample.select("market_id", "expiration_time").iter_rows():
        kw = kalshi_window(k, kalshi_ticker(end))
        if kw.get("error") or not kw.get("trades"):
            venues.append({"market_id": mid, "kalshi": None})
            continue
        kt = pl.DataFrame(kw["trades"]).with_columns(ts=pl.col("ts").str.to_datetime(time_zone=UTC))
        kt = kt.with_columns(minute=pl.col("ts").dt.truncate("1m").dt.cast_time_unit("ns"))
        kb = kt.group_by("minute").agg(k_vwap=(pl.col("yes") * pl.col("q")).sum() / pl.col("q").sum(),
                                       k_yes_ask=pl.col("yes").filter(pl.col("side") == "yes").min(),
                                       k_no_ask=pl.col("no").filter(pl.col("side") == "no").min())
        venues.append({"market_id": mid, "kalshi": kw["result"]})
        rows.append(kb.with_columns(market_id=pl.lit(mid), end=pl.lit(end)))
    kb = pl.concat(rows)
    pmf = (pl.scan_parquet(files("updown")).filter(pl.col("market_id").is_in(sample["market_id"].implode())).collect()
           .with_columns(minute=pl.col("timestamp").dt.truncate("1m")))
    pm_won = pmf.group_by("market_id").agg(pm_up=pl.col("won0").first())
    pb = pmf.group_by("market_id", "minute").agg(
        p_vwap=(pl.col("p0") * pl.col("quantity")).sum() / pl.col("quantity").sum(),
        p_up_ask=pl.col("p0").filter(pl.col("tb0")).min(), p_down_ask=(1 - pl.col("p0")).filter(~pl.col("tb0")).min())
    j = kb.join(pb, on=["market_id", "minute"], how="inner").filter(
        (pl.col("minute") < pl.col("end")) & (pl.col("minute") >= pl.col("end") - pl.duration(minutes=15)))
    pmfee = lambda p: p * CRYPTO[0] * (p * (1 - p)) ** CRYPTO[1]
    kfee = pl.col("k_yes_ask").map_elements(lambda p: fee_per_contract(p, 100), return_dtype=pl.Float64)
    kfee_no = pl.col("k_no_ask").map_elements(lambda p: fee_per_contract(p, 100), return_dtype=pl.Float64)
    j = j.with_columns(diff=pl.col("k_vwap") - pl.col("p_vwap"),
                       basket_a=pl.col("k_yes_ask") + pl.col("p_down_ask"), basket_b=pl.col("k_no_ask") + pl.col("p_up_ask"))
    j = j.with_columns(fee_a=kfee + pmfee(pl.col("p_down_ask")), fee_b=kfee_no + pmfee(pl.col("p_up_ask")))
    j = j.with_columns(net_a=1 - pl.col("basket_a") - pl.col("fee_a"), net_b=1 - pl.col("basket_b") - pl.col("fee_b"))
    net = pl.concat([j.select("market_id", "minute", net=pl.col("net_a")), j.select("market_id", "minute", net=pl.col("net_b"))]).drop_nulls()
    ven = pl.DataFrame(venues).join(pm_won, on="market_id")
    both = ven.filter(pl.col("kalshi").is_in(["yes", "no"]))
    disagree = both.filter((pl.col("kalshi") == "yes") != (pl.col("pm_up") == 1))
    pos = net.filter(pl.col("net") >= 0.01)
    # same-venue baseline: the same proxy applied to Up + Down on one venue (true cost is >= $1)
    pm_self = j.select(s=pl.col("p_up_ask") + pl.col("p_down_ask")).drop_nulls()
    k_self = j.select(s=pl.col("k_yes_ask") + pl.col("k_no_ask")).drop_nulls()
    # realised P&L of each basket, including windows where the venues settled differently
    jr = j.join(ven.select("market_id", k_yes=(pl.col("kalshi") == "yes").cast(pl.Float64), pm_up=pl.col("pm_up")), on="market_id")
    ra = jr.filter(pl.col("net_a").is_not_null()).select("market_id", v=pl.col("k_yes") + (1 - pl.col("pm_up")) - pl.col("basket_a") - pl.col("fee_a"))
    rb = jr.filter(pl.col("net_b").is_not_null()).select("market_id", v=(1 - pl.col("k_yes")) + pl.col("pm_up") - pl.col("basket_b") - pl.col("fee_b"))
    real = pl.concat([ra, rb]).with_columns(w=pl.lit(1.0)).rename({"market_id": "cluster"})
    res = {"definition": "Random 200 Polymarket BTC 15-minute Up/Down windows (6 Jan-28 Feb 2026) matched to Kalshi KXBTC15M "
                         "by window end. Per-minute VWAPs compared; cross-venue basket = Yes on one venue + Down/No on the other "
                         "at per-minute ask proxies (lowest taker price), net of Kalshi taker fee (100 lots, cent rounding) and "
                         "Polymarket crypto fee. Kalshi settles on CF Benchmarks BRTI, Polymarket on Chainlink BTC/USD.",
           "windows_sampled": n_windows, "windows_matched_on_kalshi": both.height, "matched_minutes": j.height,
           "results_disagree": disagree.height, "results_disagree_share": disagree.height / both.height if both.height else None,
           "vwap_diff_kalshi_minus_pm_c": {"mean": 100 * float(j["diff"].mean()), "mean_abs": 100 * float(j["diff"].abs().mean()),
                                           "p90_abs": 100 * float(j["diff"].abs().quantile(0.9)),
                                           "corr": float(np.corrcoef(j["k_vwap"], j["p_vwap"])[0, 1])},
           "basket_minutes": net.height, "basket_net_median_c": 100 * float(net["net"].median()),
           "basket_net_1c_plus_minutes": pos.height, "basket_net_1c_plus_windows": pos["market_id"].n_unique(),
           "basket_net_1c_plus_mean_c": 100 * float(pos["net"].mean()) if pos.height else None,
           "same_venue_proxy_sum_median_c": {"polymarket_up_plus_down": 100 * float(pm_self["s"].median()),
                                             "kalshi_yes_plus_no": 100 * float(k_self["s"].median()),
                                             "polymarket_share_below_99c": float((pm_self["s"] < 0.99).mean()),
                                             "kalshi_share_below_99c": float((k_self["s"] < 0.99).mean())},
           "basket_realised_pnl_per_set": summarise(real)}
    save("h6", res)



def h6_sync(window_s=10):
    """H6 with near-simultaneous prices: at every 10-second mark, the last taker-buy price of each side on each
    venue within the previous `window_s` seconds. Same-venue sums show how far the proxy is from a real ask."""
    sys.path.insert(0, str(hf.ROOT))
    from prlib.fees import fee_per_contract
    prev = json.loads((OUT / "h6.json").read_text())
    um = updown_markets().filter((pl.col("coin") == "Bitcoin") & (pl.col("win") == 15)
                                 & (pl.col("expiration_time") >= pl.datetime(2026, 1, 6, time_zone=UTC))
                                 & (pl.col("expiration_time") < pl.datetime(2026, 3, 1, time_zone=UTC)))
    sample = um.sample(prev["windows_sampled"], seed=SEED)
    legs, results = [], []
    for mid, end in sample.select("market_id", "expiration_time").iter_rows():
        p = D / "kalshi_h6" / f"{kalshi_ticker(end)}.json"
        kw = json.loads(p.read_text()) if p.exists() else {}
        if not kw.get("trades"):
            continue
        results.append({"market_id": mid, "k_won": 1.0 if kw["result"] == "yes" else 0.0})
        kt = pl.DataFrame(kw["trades"]).with_columns(ts=pl.col("ts").str.to_datetime(time_zone=UTC).dt.cast_time_unit("ns"))
        legs.append(kt.select("ts", price=pl.when(pl.col("side") == "yes").then(pl.col("yes")).otherwise(pl.col("no")),
                              leg=pl.when(pl.col("side") == "yes").then(pl.lit("k_yes")).otherwise(pl.lit("k_no")))
                    .with_columns(market_id=pl.lit(mid), end=pl.lit(end)))
    pmf = (pl.scan_parquet(files("updown")).filter(pl.col("market_id").is_in(sample["market_id"].implode())).collect())
    pm_won = pmf.group_by("market_id").agg(pm_up=pl.col("won0").first())
    pml = pmf.select("market_id", ts="timestamp", price=pl.when(pl.col("tb0")).then(pl.col("p0")).otherwise(1 - pl.col("p0")),
                     leg=pl.when(pl.col("tb0")).then(pl.lit("p_up")).otherwise(pl.lit("p_down")))
    ends = sample.select("market_id", end="expiration_time")
    allp = pl.concat([pl.concat(legs).select("market_id", "ts", "price", "leg"), pml], how="vertical_relaxed").join(ends, on="market_id")
    allp = allp.filter((pl.col("ts") < pl.col("end")) & (pl.col("ts") >= pl.col("end") - pl.duration(minutes=15)))
    marks = (ends.with_columns(t=pl.datetime_ranges(pl.col("end") - pl.duration(minutes=15) + pl.duration(seconds=window_s),
                                                     pl.col("end"), interval=f"{window_s}s", closed="left"))
             .explode("t").select("market_id", pl.col("t").dt.cast_time_unit("ns")))
    snap = None
    for leg in ["k_yes", "k_no", "p_up", "p_down"]:
        x = allp.filter(pl.col("leg") == leg).select("market_id", "ts", pl.col("price").alias(leg)).sort("market_id", "ts")
        m = marks.sort("market_id", "t").join_asof(x, left_on="t", right_on="ts", by="market_id", strategy="backward",
                                      tolerance=f"{window_s}s").drop("ts")
        snap = m if snap is None else snap.join(m, on=["market_id", "t"])
    pmfee = lambda c: pl.col(c) * CRYPTO[0] * (pl.col(c) * (1 - pl.col(c))) ** CRYPTO[1]
    kf = lambda c: pl.col(c).map_elements(lambda p: fee_per_contract(p, 100), return_dtype=pl.Float64)
    snap = snap.with_columns(pm_self=pl.col("p_up") + pl.col("p_down"), k_self=pl.col("k_yes") + pl.col("k_no"),
                             a=pl.col("k_yes") + pl.col("p_down"), b=pl.col("k_no") + pl.col("p_up"))
    snap = snap.with_columns(net_a=1 - pl.col("a") - kf("k_yes") - pmfee("p_down"),
                             net_b=1 - pl.col("b") - kf("k_no") - pmfee("p_up"))
    snap = snap.join(pl.DataFrame(results), on="market_id").join(pm_won, on="market_id")
    res = {"definition": f"Near-simultaneous version: last taker-buy price per side per venue within {window_s}s of each "
                         f"{window_s}-second mark. Fees as in h6.", "snapshots": snap.height}
    for nm in ["pm_self", "k_self"]:
        s_ = snap[nm].drop_nulls()
        res[nm + "_sum_c"] = {"n": s_.len(), "median": 100 * float(s_.median()), "share_below_99c": float((s_ < 0.99).mean())}
    na = snap.filter(pl.col("net_a").is_not_null()); nb = snap.filter(pl.col("net_b").is_not_null())
    res["cross_venue_net_c"] = {"n": na.height + nb.height,
                                "median": 100 * float(pl.concat([na["net_a"], nb["net_b"]]).median()),
                                "share_net_1c_plus": float((pl.concat([na["net_a"], nb["net_b"]]) >= 0.01).mean())}
    # flag only when the same-venue sums at that snapshot are sane (>= 99c), i.e. the proxy is not stale on that venue
    sane = snap.filter((pl.col("pm_self") >= 0.99) & (pl.col("k_self") >= 0.99))
    sv = pl.concat([sane.select("market_id", v=pl.col("net_a")), sane.select("market_id", v=pl.col("net_b"))]).drop_nulls()
    res["cross_venue_net_when_both_venues_sane"] = {"n": sv.height, "median_c": 100 * float(sv["v"].median()) if sv.height else None,
                                                    "share_net_1c_plus": float((sv["v"] >= 0.01).mean()) if sv.height else None,
                                                    "windows_with_1c_plus": sv.filter(pl.col("v") >= 0.01)["market_id"].n_unique()}
    # realised P&L of the flagged baskets, settlement differences included
    fa = sane.filter(pl.col("net_a") >= 0.01).select("market_id", v=pl.col("k_won") + (1 - pl.col("pm_up")) - 1 + pl.col("net_a"))
    fb = sane.filter(pl.col("net_b") >= 0.01).select("market_id", v=(1 - pl.col("k_won")) + pl.col("pm_up") - 1 + pl.col("net_b"))
    fl = pl.concat([fa, fb]).with_columns(w=pl.lit(1.0)).rename({"market_id": "cluster"})
    res["flagged_baskets_realised"] = summarise(fl) if fl.height else None
    pre = pl.concat([sane.filter(pl.col("net_a") >= 0.01)["net_a"], sane.filter(pl.col("net_b") >= 0.01)["net_b"]])
    res["flagged_baskets_expected_net_c_before_settlement"] = 100 * float(pre.mean()) if pre.len() else None
    res["flagged_baskets_both_legs_lost"] = int((fl["v"] < -0.5).sum()) if fl.height else 0
    save("h6_sync", res)



def h3_resting():
    """H3 resting-quote proxy: each hour, offer the cheap side (under 10c) at fv + d; fills only on trade-through."""
    cat = markets().select("market_id", "category")
    f = (pl.scan_parquet(files("sample")).join(cat.lazy(), on="market_id", how="left")
         .filter(pl.col("won0").is_not_null()).collect())
    res = {"definition": "Same 1-in-25 market sample and hourly fair value as H9. When outcome 0 is under 10c we offer it at "
                         "fv + d; when outcome 1 is under 10c we offer outcome 1 at (1 - fv) + d. One contract per hour, "
                         "trade-through fills only, held to settlement. pnl per contract = sale price - payout."}
    for every in ["1h", "5m"]:
        for d in [0.0, 0.01, 0.02]:
            h = quote_sim(f, d, lo=0.0, hi=1.0, every=every)
            a = h.filter((pl.col("fv") < 0.10) & pl.col("ask_fill")).select("market_id", "category", v=pl.col("ask") - pl.col("won0"))
            b = h.filter((pl.col("fv") > 0.90) & pl.col("bid_fill")).select("market_id", "category", v=pl.col("won0") - pl.col("bid"))
            x = pl.concat([a, b]).with_columns(w=pl.lit(1.0)).rename({"market_id": "cluster"})
            r = summarise(x)
            r["fills"] = x.height
            r["by_category"] = {c: summarise(x.filter(pl.col("category") == c)) for c in sorted(x["category"].drop_nulls().unique())}
            res[f"requote_{every}_offset_{int(round(d * 100))}c"] = r
    save("h3_resting", res)



def h2_curve():
    """Full calibration curve from calib/ aggregates (every fill, both tokens), clustered by market."""
    c = (pl.scan_parquet(files("calib")).group_by("market_id", "bucket")
         .agg(pl.col("q").sum(), pl.col("qp").sum(), pl.col("qw").sum()).collect(engine="streaming"))
    rows = []
    for b in sorted(c["bucket"].unique()):
        g = c.filter(pl.col("bucket") == b).sort("market_id").with_columns(v=pl.col("qp") - pl.col("qw"))
        ci = boot(g["v"].to_numpy(), g["q"].to_numpy()) if g.height >= 30 else [None, None]
        rows.append({"bucket": int(b), "markets": g.height, "contracts": float(g["q"].sum()),
                     "avg_price_c": 100 * float(g["qp"].sum() / g["q"].sum()), "win_rate_c": 100 * float(g["qw"].sum() / g["q"].sum()),
                     "gap_c": 100 * float(g["v"].sum() / g["q"].sum()), "gap_ci_c": ci})
    save("h2_curve", {"definition": "Contract-weighted price vs payout rate by price bucket, all fills Jan-Feb 2026", "buckets": rows})
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(6, 5.2), dpi=150)
    x = [r["avg_price_c"] for r in rows]; y = [r["win_rate_c"] for r in rows]
    ax.plot([0, 100], [0, 100], color="#999", lw=1, ls="--", label="Perfect calibration")
    ax.plot(x, y, marker="o", color="#1f5fa8", lw=1.6, label="Polymarket, Jan-Feb 2026")
    ax.set_xlabel("Average traded price (cents)"); ax.set_ylabel("Share that paid out (cents per contract)")
    ax.set_title("Polymarket calibration, 200k markets", fontsize=11)
    ax.set_xlim(0, 100); ax.set_ylim(0, 100); ax.grid(alpha=0.3); ax.legend(loc="upper left", frameon=False)
    fig.tight_layout()
    p = hf.ROOT / "research/figures"
    p.mkdir(parents=True, exist_ok=True)
    fig.savefig(p / "polymarket_calibration.png")


if __name__ == "__main__":
    for h in sys.argv[1:]:
        globals()[h]()
