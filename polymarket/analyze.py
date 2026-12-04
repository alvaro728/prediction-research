"""H2 and H3 on Polymarket, with trader identity (Phase 1 tests in docs/polymarket-plan.md).

  python -m polymarket.analyze --start 2026-01-01 --end 2026-02-28

Same method as notebooks/H2_H3_calibration.ipynb: contract-weighted means and a
95% bootstrap that resamples whole markets (n = 2000, seed 7). Everything is
aggregated per market while streaming, so two months (~55M fills) fit in 8 GB.
Writes data/polymarket/derived/h2_h3_<start>_<end>.json.

Definitions (cheap side = the side of a fill priced under 10c):
  H2 gap     = avg cheap price - share of cheap contracts that paid out
  H3 maker   = maker sold the cheap side to a taker buying it: pnl = c - won
  mirror     = maker bought the cheap side from a taker selling it: pnl = won - c
  taker pnl  = won - taker price - taker fee
Makers pay no fees on Polymarket; their rebates are ignored (conservative).

Fees: the dataset's has_fee flag misses fee-charging markets (for example the
February 15-minute crypto markets), so the published rules are applied by date,
erring towards charging: every crypto Up/Down market from 5 Jan 2026 and every
sports market from 18 Feb 2026 (only new NCAAB and Serie A markets really paid).
"""
from __future__ import annotations

import argparse
import json

import numpy as np
import polars as pl

from . import hf
from .fees import CRYPTO, SPORTS

D = hf.ROOT / "data/polymarket"
N_BOOT, SEED = 2000, 7


def scan(start, end) -> tuple[pl.LazyFrame, int]:
    files = [str(D / f"longshots/{d}.parquet") for d in hf.days(start, end)]
    files = [f for f in files if (D / "longshots" / f.split("/")[-1]).exists()]
    q = (pl.read_parquet(hf.download("markets.parquet"), columns=["market_id", "question"])
         .with_columns(pl.col("market_id").cast(pl.Utf8), updown=pl.col("question").str.contains("Up or Down"))
         .drop("question").lazy())
    t = (pl.scan_parquet(files)
         .select("timestamp", "market_id", "category", "quantity", "c", "cw", "tp", "taker_bought_cheap",
                 "maker_address", "expiration_time")
         .join(q, on="market_id", how="left"))
    ts = pl.col("timestamp")
    charged = (((pl.col("category") == "Crypto") & pl.col("updown").fill_null(False) & (ts >= pl.datetime(2026, 1, 5, time_zone="UTC")))
               | ((pl.col("category") == "Sports") & (ts >= pl.datetime(2026, 2, 18, time_zone="UTC"))))
    rate = pl.when(pl.col("category") == "Crypto").then(CRYPTO[0]).otherwise(SPORTS[0])
    expo = pl.when(pl.col("category") == "Crypto").then(CRYPTO[1]).otherwise(SPORTS[1])
    fee = pl.when(charged).then(pl.col("tp") * rate * (pl.col("c") * (1 - pl.col("c"))).pow(expo)).otherwise(0.0)
    hours = (pl.col("expiration_time") - ts).dt.total_seconds() / 3600
    tb = pl.col("taker_bought_cheap")
    t = t.with_columns(
        category=pl.col("category").fill_null("Unknown"),
        fee=fee,
        maker_pnl=pl.when(tb).then(pl.col("c") - pl.col("cw")).otherwise(pl.col("cw") - pl.col("c")),
        gap=pl.col("c") - pl.col("cw"),
        price_band=pl.when(pl.col("c") < 0.02).then(pl.lit("0-2c")).when(pl.col("c") < 0.05).then(pl.lit("2-5c")).otherwise(pl.lit("5-10c")),
        time_left=pl.when(hours < 1).then(pl.lit("a <1h")).when(hours < 24).then(pl.lit("b 1-24h"))
                    .when(hours < 168).then(pl.lit("c 1-7d")).when(hours.is_not_null()).then(pl.lit("d 7d+")).otherwise(pl.lit("unknown")),
        month=ts.dt.strftime("%Y-%m"),
    ).with_columns(taker_pnl=-pl.col("maker_pnl") - pl.col("fee"))
    return t, len(files)


def per_market(lf: pl.LazyFrame, keys: list[str]) -> pl.DataFrame:
    """Per (market, keys) contract-weighted sums of every value we report."""
    w = pl.col("quantity")
    return (lf.group_by(["market_id", *keys])
            .agg(n=pl.len(), w=w.sum(), c=(pl.col("c") * w).sum(), cw=(pl.col("cw") * w).sum(),
                 gap=(pl.col("gap") * w).sum(), maker_pnl=(pl.col("maker_pnl") * w).sum(),
                 taker_pnl=(pl.col("taker_pnl") * w).sum(), fee=(pl.col("fee") * w).sum())
            .collect(engine="streaming"))


def boot(v: np.ndarray, w: np.ndarray):
    if len(v) < 2:
        return [float("nan"), float("nan")]
    rng = np.random.default_rng(SEED)
    est = []
    step = max(1, min(100, 20_000_000 // len(v)))
    done = 0
    while done < N_BOOT:
        k = min(step, N_BOOT - done)
        idx = rng.integers(0, len(v), size=(k, len(v)))
        est.append(v[idx].sum(1) / w[idx].sum(1))
        done += k
    return [100 * float(x) for x in np.percentile(np.concatenate(est), [2.5, 97.5])]


def summ(g: pl.DataFrame, value: str, min_markets: int = 30) -> dict:
    W = float(g["w"].sum())
    out = {"fills": int(g["n"].sum()), "markets": g["market_id"].n_unique(), "contracts": W,
           "avg_price_c": 100 * float(g["c"].sum()) / W, "win_rate_c": 100 * float(g["cw"].sum()) / W,
           "fee_c": 100 * float(g["fee"].sum()) / W, "mean_c": 100 * float(g[value].sum()) / W}
    if out["markets"] >= min_markets:
        out["ci_c"] = boot(g[value].to_numpy(), g["w"].to_numpy())
    else:
        out["note"] = "too few markets"
    return out


def split(g: pl.DataFrame, key: str, value: str) -> dict:
    return {str(k): summ(g.filter(pl.col(key) == k), value) for k in g[key].unique().sort().to_list()}


def concentration(h3: pl.LazyFrame) -> dict:
    m = (h3.group_by("maker_address")
         .agg(q=pl.col("quantity").sum(), pnl=(pl.col("maker_pnl") * pl.col("quantity")).sum(),
              markets=pl.col("market_id").n_unique())
         .collect(engine="streaming").sort("q", descending=True).with_row_index("rank"))
    total = float(m["pnl"].sum())
    out = {"makers": m.height, "total_pnl_usd": total, "tiers": {}}
    for name, a, b in [("top 10", 0, 10), ("11-100", 10, 100), ("101-1,000", 100, 1000), ("rest", 1000, 10**12)]:
        s = m.filter((pl.col("rank") >= a) & (pl.col("rank") < b))
        if s.height:
            out["tiers"][name] = {"makers": s.height, "contracts_share": float(s["q"].sum() / m["q"].sum()),
                                  "pnl_usd": float(s["pnl"].sum()),
                                  "pnl_per_contract_c": 100 * float(s["pnl"].sum() / s["q"].sum()),
                                  "share_profitable": float((s["pnl"] > 0).mean())}
    act = m.filter(pl.col("markets") >= 20)
    out["makers_20plus_markets"] = act.height
    if act.height:
        out["share_profitable_20plus_markets"] = float((act["pnl"] > 0).mean())
        out["median_pnl_per_contract_c_20plus"] = 100 * float((act["pnl"] / act["q"]).median())
    top = m.sort("pnl", descending=True)
    out["top10_by_pnl_usd"] = float(top.head(10)["pnl"].sum())
    out["bottom10_by_pnl_usd"] = float(top.tail(10)["pnl"].sum())
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    a = ap.parse_args(argv)
    t, ndays = scan(a.start, a.end)
    keys = ["taker_bought_cheap", "category", "price_band", "time_left", "month"]
    g = per_market(t, keys)
    allm = g.group_by("market_id").agg(pl.exclude(keys).sum())
    h3g = g.filter(pl.col("taker_bought_cheap"))
    mir = g.filter(~pl.col("taker_bought_cheap"))

    def roll(df, key=None):
        cols = ["market_id"] + ([key] if key else [])
        return df.group_by(cols).agg(pl.exclude(keys + ["market_id"]).sum())

    counts = t.select(makers=pl.col("maker_address").n_unique(), fills=pl.len()).collect(engine="streaming")
    res = {
        "window": [a.start, a.end], "days_loaded": ndays,
        "sample": {"cheap_fills": int(counts["fills"][0]), "markets": allm.height, "makers": int(counts["makers"][0]),
                   "fee_share_of_contracts": float(g.filter(pl.col("fee") > 0)["w"].sum() / g["w"].sum())},
        "h2": {"all": summ(allm, "gap"),
               "by_category": split(roll(g, "category"), "category", "gap"),
               "by_price_band": split(roll(g, "price_band"), "price_band", "gap"),
               "by_month": split(roll(g, "month"), "month", "gap")},
        "h3": {"maker_sells_cheap": summ(roll(h3g), "maker_pnl"),
               "taker_buys_cheap": summ(roll(h3g), "taker_pnl"),
               "by_category": split(roll(h3g, "category"), "category", "maker_pnl"),
               "by_price_band": split(roll(h3g, "price_band"), "price_band", "maker_pnl"),
               "by_time_left": split(roll(h3g, "time_left"), "time_left", "maker_pnl"),
               "by_month": split(roll(h3g, "month"), "month", "maker_pnl"),
               "concentration": concentration(t.filter(pl.col("taker_bought_cheap")))},
        "mirror": {"maker_buys_cheap": summ(roll(mir), "maker_pnl"),
                   "by_category": split(roll(mir, "category"), "category", "maker_pnl")},
    }
    D.joinpath("derived").mkdir(parents=True, exist_ok=True)
    out = D / f"derived/h2_h3_{a.start}_{a.end}.json"
    out.write_text(json.dumps(res, indent=1))
    print("wrote", out)


if __name__ == "__main__":
    main()
