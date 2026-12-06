"""H2/H3 intervals on the Kalshi smoke sample, resampled by market, event and series (R1 audit, 6 Dec 2026). Run: python3 research/recluster_h2_h3.py"""
import sys; sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
import numpy as np, pandas as pd
from pathlib import Path
from prlib.fees import taker_fee, maker_fee, DIRECT
ROOT=Path(__file__).resolve().parents[1]
def cluster_ci(df, value, weight, cluster, n=2000):
    rng = np.random.default_rng(7)
    g = df.groupby(cluster).apply(lambda x: pd.Series({"v": (x[value]*x[weight]).sum(), "w": x[weight].sum()}), include_groups=False)
    v, w = g.v.to_numpy(), g.w.to_numpy()
    idx = rng.integers(0, len(v), size=(n, len(v)))
    est = v[idx].sum(1)/w[idx].sum(1)
    return tuple(np.percentile(est,[2.5,97.5])), len(v)
m = pd.read_csv(ROOT/"data/h2/markets.csv.gz"); t = pd.read_csv(ROOT/"data/h2/trades.csv.gz")
cols=["ticker","result","category","series_ticker","fee_type","fee_multiplier"]+(["event_ticker"] if "event_ticker" in m else [])
t = t.merge(m[cols], on="ticker")
if "event_ticker" not in t: t["event_ticker"]=t.ticker.str.rsplit("-",n=1).str[0]
t["yes_won"]=(t.result=="yes").astype(float)
t["taker_price"]=np.where(t.taker_side=="yes",t.yes_price,t.no_price)
t["taker_won"]=(t.taker_side==t.result).astype(float)
mult=t.fee_multiplier.fillna(1.0).astype(float); mm=np.where(t.fee_type.fillna("").str.contains("maker"),mult,0.0)
c=t["count"].clip(lower=1e-9)
t["maker_fee_pc"]=[maker_fee(p,n,x,DIRECT)/n for p,n,x in zip(1-t.taker_price,c,mm)]
t["maker_pnl"]=t.taker_price-t.taker_won-t.maker_fee_pc
nolong=t[(t.taker_side=="yes")&(t.yes_price<0.10)]
w=nolong["count"]; est=100*np.average(nolong.maker_pnl,weights=w)
for cl in ["ticker","event_ticker","series_ticker"]:
    (lo,hi),k=cluster_ci(nolong,"maker_pnl","count",cl)
    print(f"H3 maker NO vs YES longshots: {est:+.2f}c  cluster={cl:13s} n_clusters={k:5d}  CI {100*lo:+.2f} to {100*hi:+.2f}")
low=t[t.yes_price<0.10]; p=np.average(low.yes_price,weights=low["count"]); r=np.average(low.yes_won,weights=low["count"])
for cl in ["ticker","event_ticker","series_ticker"]:
    (lo,hi),k=cluster_ci(low,"yes_won","count",cl)
    print(f"H2 gap: {100*(p-r):.2f}c  cluster={cl:13s} n={k:5d}  CI {100*(p-hi):+.2f} to {100*(p-lo):+.2f}")
# concentration: top series share of maker pnl
g=nolong.assign(pn=nolong.maker_pnl*nolong["count"]).groupby("series_ticker").pn.sum().sort_values(ascending=False)
print("total maker $:",round(g.sum(),2)," top5 series share:",round(g.head(5).sum()/g.sum(),2)); print(g.head(8).round(2))
