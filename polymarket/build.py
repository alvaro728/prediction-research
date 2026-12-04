"""Build the derived longshot and calibration tables from Polymarket day partitions.

  python -m polymarket.build --start 2026-02-01 --end 2026-02-28

Every fill is rewritten from the taker's side: a taker who sold token A at p is
economically a buyer of A's complement at 1 - p. Per fill we keep the cheap side
(price under 10c) whether the taker bought it or the maker did, and we keep a
(market, price bucket) calibration aggregate over both sides of every fill.
Fills in markets still unresolved on 29 Mar 2026 (winner null) and self-trades
(maker == taker) are dropped.

Outputs (git-ignored, under data/polymarket/):
  longshots/<date>.parquet   one row per fill with a side under 10c
  calib/<date>.parquet       per (market, bucket) sums for the calibration curve
"""
from __future__ import annotations

import argparse
import sys

import polars as pl

from . import hf

OUT = hf.ROOT / "data/polymarket"
COLS = ["timestamp", "market_id", "category", "price", "quantity", "winner",
        "maker_address", "taker_address", "taker_bought"]
EDGES = [0, 0.02, 0.05, 0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90, 0.95, 0.98]
CHEAP = 0.10


def markets() -> pl.DataFrame:
    p = hf.download("markets.parquet")
    return (pl.read_parquet(p, columns=["market_id", "has_fee", "close_time", "expiration_time"])
            .with_columns(pl.col("market_id").cast(pl.Utf8)))


def bucket(col: str) -> pl.Expr:
    e = pl.lit(0)
    for i, x in enumerate(EDGES[1:], 1):
        e = pl.when(pl.col(col) >= x).then(pl.lit(i)).otherwise(e)
    return e.alias("bucket")


def process_day(day, mk: pl.DataFrame, keep_raw: bool = False) -> dict:
    path = hf.download(hf.trades_path(day))
    t = (pl.read_parquet(path, columns=COLS)
         .filter(pl.col("winner").is_not_null() & (pl.col("maker_address") != pl.col("taker_address"))
                 & (pl.col("quantity") > 0) & (pl.col("price") > 0) & (pl.col("price") < 1))
         .with_columns(won=pl.col("winner").cast(pl.Float64)))
    # taker-side price and outcome
    t = t.with_columns(
        tp=pl.when(pl.col("taker_bought")).then(pl.col("price")).otherwise(1 - pl.col("price")),
        tw=pl.when(pl.col("taker_bought")).then(pl.col("won")).otherwise(1 - pl.col("won")),
    )
    # calibration over both sides of each fill
    both = pl.concat([
        t.select("market_id", "category", "quantity", p=pl.col("price"), w=pl.col("won")),
        t.select("market_id", "category", "quantity", p=1 - pl.col("price"), w=1 - pl.col("won")),
    ])
    calib = (both.with_columns(bucket("p"))
             .group_by("market_id", "category", "bucket")
             .agg(q=pl.col("quantity").sum(), qp=(pl.col("quantity") * pl.col("p")).sum(),
                  qw=(pl.col("quantity") * pl.col("w")).sum(), n=pl.len()))
    # fills with a cheap side
    ls = (t.filter((pl.col("tp") < CHEAP) | (pl.col("tp") > 1 - CHEAP))
          .with_columns(
              taker_bought_cheap=pl.col("tp") < CHEAP,
              c=pl.when(pl.col("tp") < CHEAP).then(pl.col("tp")).otherwise(1 - pl.col("tp")),
              cw=pl.when(pl.col("tp") < CHEAP).then(pl.col("tw")).otherwise(1 - pl.col("tw")))
          .select("timestamp", "market_id", "category", "quantity", "c", "cw", "tp",
                  "taker_bought_cheap", "maker_address", "taker_address")
          .join(mk, on="market_id", how="left"))
    OUT.joinpath("longshots").mkdir(parents=True, exist_ok=True)
    OUT.joinpath("calib").mkdir(parents=True, exist_ok=True)
    ls.write_parquet(OUT / f"longshots/{day}.parquet")
    calib.write_parquet(OUT / f"calib/{day}.parquet")
    if not keep_raw:
        path.unlink()
    return {"day": str(day), "fills": t.height, "cheap_fills": ls.height}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--keep-raw", action="store_true")
    a = ap.parse_args(argv)
    mk = markets()
    for d in hf.days(a.start, a.end):
        if (OUT / f"longshots/{d}.parquet").exists():
            continue
        print(process_day(d, mk, a.keep_raw), flush=True)


if __name__ == "__main__":
    sys.exit(main())
