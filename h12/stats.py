"""P&L, event-clustered bootstrap, concentration checks and the stage 1 verdict (pre-registration sections 5, 8, 9).

Primary metric: mean net P&L per filled contract, `pnl = payoff - q - maker_fee`, one contract per market, equal
weight, ratio of sums over events `theta = sum_e V_e / sum_e n_e`. Bootstrap: percentile, 10,000 resamples,
seed 7, same draw scheme as `polymarket.analyze.boot`, clusters in sorted order. All P&L is kept in integer
micro-dollars until the final conversion to cents.

Nothing here reads a result itself. Callers pass payoffs that were joined behind the `--unblind` guard.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import (BOOT_SEED, EVENT_SHARE_MAX, KILL_WORDING, MICRO, MIN_CLUSTERS, N_BOOT, N_BUCKETS,
                     SURVIVE_WORDING)


def pnl_micro(q_micro: int, result: str, fee_micro: int) -> int:
    """Net P&L of one NO contract bought at q: payoff 1 if the market resolved no, else 0, minus q and the fee."""
    if result not in ("yes", "no"):
        raise ValueError(f"not a binary result: {result!r}")
    return (MICRO if result == "no" else 0) - q_micro - fee_micro


def bucket_index(y0_micro: int) -> int:
    """Ten fixed 10c buckets of the entry YES price: lower edge in, upper edge out, 100c in the last bucket."""
    return min(N_BUCKETS - 1, max(0, y0_micro // (MICRO // N_BUCKETS)))


def bucket_label(i: int) -> str:
    return f"{10 * i}-{10 * (i + 1)}c"


def cluster_table(df: pd.DataFrame, cluster: str, value: str = "pnl_micro", all_clusters=None):
    """Sorted cluster ids with summed value (dollars) and contract counts. all_clusters adds zero-fill clusters."""
    g = df.groupby(cluster).agg(v=(value, "sum"), w=(value, "size"))
    if all_clusters is not None:
        g = g.reindex(sorted(set(all_clusters) | set(g.index)), fill_value=0)
    g = g.sort_index()
    return g.index.to_numpy(), g["v"].to_numpy(dtype=float) / MICRO, g["w"].to_numpy(dtype=float)


def cluster_bootstrap(v: np.ndarray, w: np.ndarray, n_boot: int = N_BOOT, seed: int = BOOT_SEED,
                      levels: tuple[int, ...] = (95, 90)) -> dict[int, tuple[float, float]]:
    """Percentile intervals in cents per contract for each two-sided level, from one stream of draws."""
    if len(v) < 2:
        return {lv: (float("nan"), float("nan")) for lv in levels}
    rng = np.random.default_rng(seed)
    est, done = [], 0
    step = max(1, min(100, 20_000_000 // len(v)))
    while done < n_boot:
        k = min(step, n_boot - done)
        idx = rng.integers(0, len(v), size=(k, len(v)))
        with np.errstate(invalid="ignore", divide="ignore"):
            est.append(v[idx].sum(1) / w[idx].sum(1))
        done += k
    e = np.concatenate(est)
    out = {}
    for lv in levels:
        a = (100 - lv) / 2
        lo, hi = np.nanpercentile(e, [a, 100 - a])
        out[lv] = (100 * float(lo), 100 * float(hi))
    return out


def cr1_se_cents(v: np.ndarray, w: np.ndarray) -> float:
    """Cluster-robust linearised standard error of theta = sum v / sum w with the CR1 factor G/(G-1), in cents."""
    g, W = len(v), w.sum()
    if g < 2 or W == 0:
        return float("nan")
    theta = v.sum() / W
    u = v - theta * w
    return 100 * math.sqrt(g / (g - 1) * float((u ** 2).sum())) / W


@dataclass(frozen=True)
class Interval:
    clusters: int
    contracts: float
    mean_c: float
    ci95_c: tuple[float, float]
    ci90_c: tuple[float, float]
    se_cr1_c: float
    note: str = ""


def interval(df: pd.DataFrame, cluster: str, all_clusters=None, n_boot: int = N_BOOT, seed: int = BOOT_SEED) -> Interval:
    _, v, w = cluster_table(df, cluster, all_clusters=all_clusters)
    W = float(w.sum())
    ci = cluster_bootstrap(v, w, n_boot, seed)
    n_pos = int((w > 0).sum())
    note = f"under {MIN_CLUSTERS} clusters" if n_pos < MIN_CLUSTERS else ""
    return Interval(len(v), W, 100 * float(v.sum()) / W if W else float("nan"), ci[95], ci[90], cr1_se_cents(v, w), note)


def concentration(df: pd.DataFrame) -> dict:
    """Leave-one-bucket-out and single-event share, section 8. Evaluated only when total dollar P&L is positive.

    A12 at eef3931: the event share is signed dollar P&L over that total, not the absolute value. "More than
    50%" does not fire at exactly 50%. A tie for the best bucket drops the lower YES-price bucket. If dropping
    it leaves no contracts, the clause fires and is labelled.

    df needs columns: pnl_micro, y0_micro, event_ticker. Returns the facts plus `fires` (the kill clause).
    """
    total = int(df["pnl_micro"].sum())
    b = df.assign(bucket=df["y0_micro"].map(bucket_index))
    by_b = b.groupby("bucket")["pnl_micro"].agg(["sum", "size"]).reindex(range(N_BUCKETS), fill_value=0)
    out = {"total_pnl_dollars": total / MICRO, "buckets": [
        {"bucket": bucket_label(i), "contracts": int(r["size"]), "pnl_dollars": int(r["sum"]) / MICRO,
         "share": (int(r["sum"]) / total if total > 0 else None)} for i, r in by_b.iterrows()]}
    if total <= 0:
        out.update(evaluated=False, fires=False, reason="total dollar P&L is not positive; clause not evaluated")
        return out
    best = int(by_b["sum"].idxmax())          # A12: ties drop the lower YES-price bucket (lowest index)
    rest = b[b["bucket"] != best]
    n_rest = len(rest)
    loo_c = 100 * int(rest["pnl_micro"].sum()) / MICRO / n_rest if n_rest else float("nan")
    ev = b.groupby("event_ticker")["pnl_micro"].sum()
    top_event = ev.idxmax()
    top_val = int(ev.loc[top_event])          # signed; a large loss is not "more than 50%" of a positive total
    share = top_val / total
    bucket_fires = (n_rest == 0) or not loo_c > 0     # no contracts left counts as not strictly positive
    out.update(evaluated=True, best_bucket=bucket_label(best), loo_mean_c=loo_c, loo_contracts=n_rest,
               loo_undefined=n_rest == 0, top_event=top_event, top_event_share=share,
               bucket_clause_fires=bucket_fires, event_clause_fires=share > EVENT_SHARE_MAX,
               fires=bucket_fires or share > EVENT_SHARE_MAX)
    return out


def verdict(headline: Interval, conc: dict, filled_events: int | None = None) -> dict:
    """Section 9 table, stage 1 rows. Never returns a pass: stage 1 can only kill.

    Fewer than 2 filled events has no 95% lower bound above 0. That is INSUFFICIENT and counts as a kill.
    The result is that code, not a bare NaN.
    """
    n_events = int(headline.clusters) if filled_events is None else filled_events
    if n_events < 2:
        return {"code": "INSUFFICIENT", "counts_as_kill": True, "lower95_c": None, "lb_clause": True,
                "concentration_clause": None,
                "text": "fewer than 2 filled events; the 95% lower bound is not above 0, so this counts as a kill"}
    lb = headline.ci95_c[0]
    lb_kill = not lb > 0                          # "0 or less" kills; NaN also kills
    conc_kill = bool(conc.get("fires"))
    if lb_kill or conc_kill:
        return {"code": "KILLED", "text": KILL_WORDING, "lower95_c": lb, "lb_clause": lb_kill,
                "concentration_clause": conc_kill}
    return {"code": "NOT_KILLED", "text": SURVIVE_WORDING, "lower95_c": lb, "lb_clause": False,
            "concentration_clause": False}
