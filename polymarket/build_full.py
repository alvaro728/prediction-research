"""Second pass over Polymarket day partitions for H1, H4-H6 and H8-H10.

  python -m polymarket.build_full --start 2026-01-01 --end 2026-02-28

Prices are expressed for outcome 0 of each market (Yes, Up, or the first team):
  p0   price of outcome 0 in the fill
  tb0  True if the taker acquired outcome 0 (bought it, or sold outcome 1)
  won0 1 if outcome 0 won
Outputs (git-ignored, under data/polymarket/):
  updown/<date>.parquet   every fill in crypto Up/Down windows (H1, H6)
  weather/<date>.parquet  every fill in weather markets (H10)
  sample/<date>.parquet   every fill in a 1-in-25 sample of other markets (H9)
  bars/<date>.parquet     per (market, side, minute): lowest price a taker paid,
                          for markets in multi-market events (H4, H5)
"""
from __future__ import annotations

import argparse

import polars as pl

from . import hf

OUT = hf.ROOT / "data/polymarket"


def lookups():
    mk = pl.read_parquet(hf.download("markets.parquet"), columns=["market_id", "question", "category", "event_id"])
    ev_n = mk.group_by("event_id").agg(n_mk=pl.len())
    mk = (mk.join(ev_n, on="event_id", how="left")
          .with_columns(updown=pl.col("question").str.contains("Up or Down") & (pl.col("category") == "Crypto"),
                        weather=pl.col("category") == "Weather")
          .with_columns(sample=(pl.col("market_id") % 25 == 0) & ~pl.col("updown") & ~pl.col("weather"),
                        multi=(pl.col("n_mk") >= 2) & ~pl.col("updown"))
          .select(pl.col("market_id").cast(pl.Utf8), "updown", "weather", "sample", "multi"))
    pr = (pl.read_parquet(hf.download("predictions.parquet"), columns=["prediction_id", "outcome_idx"]))
    return mk, pr


def process_day(day, mk, pr):
    path = hf.download(hf.trades_path(day))
    t = (pl.read_parquet(path, columns=["timestamp", "market_id", "prediction_id", "price", "quantity", "winner",
                                         "maker_address", "taker_address", "taker_bought"])
         .filter((pl.col("maker_address") != pl.col("taker_address")) & (pl.col("quantity") > 0)
                 & (pl.col("price") > 0) & (pl.col("price") < 1))
         .join(pr, on="prediction_id", how="left")
         .filter(pl.col("outcome_idx").is_in([0, 1]))
         .join(mk, on="market_id", how="inner"))
    first = pl.col("outcome_idx") == 0
    t = t.with_columns(
        p0=pl.when(first).then(pl.col("price")).otherwise(1 - pl.col("price")),
        tb0=pl.col("taker_bought") == first,
        won0=pl.when(first).then(pl.col("winner").cast(pl.Float64)).otherwise(1 - pl.col("winner").cast(pl.Float64)),
    )
    keep = ["timestamp", "market_id", "p0", "tb0", "won0", "quantity"]
    sizes = {}
    for name, flag in [("updown", "updown"), ("weather", "weather"), ("sample", "sample")]:
        d = t.filter(pl.col(flag)).select(keep)
        OUT.joinpath(name).mkdir(parents=True, exist_ok=True)
        d.write_parquet(OUT / f"{name}/{day}.parquet")
        sizes[name] = d.height
    # ask proxy: lowest price a taker paid for each side within each minute
    tp = pl.when(pl.col("tb0")).then(pl.col("p0")).otherwise(1 - pl.col("p0"))
    b = (t.filter(pl.col("multi"))
         .with_columns(tp=tp, minute=pl.col("timestamp").dt.truncate("1m"))
         .sort("tp")
         .group_by("market_id", "tb0", "minute")
         .agg(ask=pl.col("tp").first(), q_at_ask=pl.col("quantity").filter(pl.col("tp") == pl.col("tp").min()).sum(),
              q=pl.col("quantity").sum(), won0=pl.col("won0").first()))
    OUT.joinpath("bars").mkdir(parents=True, exist_ok=True)
    b.write_parquet(OUT / f"bars/{day}.parquet")
    sizes["bars"] = b.height
    path.unlink()
    return {"day": str(day), **sizes}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    a = ap.parse_args(argv)
    mk, pr = lookups()
    for d in hf.days(a.start, a.end):
        if (OUT / f"bars/{d}.parquet").exists():
            continue
        print(process_day(d, mk, pr), flush=True)


if __name__ == "__main__":
    main()
