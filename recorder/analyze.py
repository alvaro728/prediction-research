"""Turn H1 recordings into a per-second panel and a per-window summary.

  python -m recorder.analyze data/raw/h1            # all files in a folder
  python -m recorder.analyze data/raw/h1 --size 100 --edge 0.01

For every saved book in the final --window seconds of each settled market:
  fair_yes   model probability from the running settlement average (h1_model)
  side       the leading side by the model
  vwap       average price to buy --size contracts of that side through the book
  fee        taker fee per contract (15-minute crypto series: multiplier 1, no maker fee)
  net_edge   fair(side) - vwap - fee
  no_ask     the leading side had no ask, so it could not be bought at any size

Per window: did any second show net_edge >= --edge at --size depth, and if we
had bought at the first such second, did it win? The H1 kill rule from the plan:

  Kill if under 5% of windows show 1c+ of net edge at 100-contract depth,
  or the realized loss rate on those trades is above break-even.

REST recordings use a spot proxy (Coinbase/Kraken mids). Its offset from the
real index is removed using the gap between the proxy's average and the
official strike at the window open, and the tracking error at close is
reported so you can see how much to trust the proxy. WS recordings use the
real CF Benchmarks RTI and Kalshi's own running final-minute average.
"""
from __future__ import annotations

import argparse
import bisect
import datetime as dt
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prlib.book import Book, LiveBook  # noqa: E402
from prlib.fees import DIRECT, fee_per_contract  # noqa: E402
from recorder.fillability import leading_fill  # noqa: E402
from recorder.h1_model import WINDOW, fair_yes, sigma_per_second  # noqa: E402
from recorder.records import paths_for, read_records  # noqa: E402

CFB_TO_COIN = {"BRTI": "BTC", "ETHUSD_RTI": "ETH", "SOLUSD_RTI": "SOL", "XRPUSD_RTI": "XRP", "DOGEUSD_RTI": "DOGE"}


def ts(s: str) -> float:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


class Series1s:
    """Price series sampled at whole seconds, with lookups by time."""

    def __init__(self) -> None:
        self.t: list[float] = []
        self.v: list[float] = []

    def add(self, t: float, v: float) -> None:
        self.t.append(t)
        self.v.append(v)

    def finish(self) -> None:
        order = sorted(range(len(self.t)), key=self.t.__getitem__)
        self.t = [self.t[i] for i in order]
        self.v = [self.v[i] for i in order]

    def at(self, t: float):
        i = bisect.bisect_right(self.t, t) - 1
        return self.v[i] if i >= 0 and t - self.t[i] <= 3 else None

    def between(self, a: float, b: float) -> list[float]:
        """Values with a < t <= b."""
        i, j = bisect.bisect_right(self.t, a), bisect.bisect_right(self.t, b)
        return self.v[i:j]


def load(paths):
    markets, results = {}, {}
    spot = defaultdict(Series1s)        # coin -> proxy or RTI series
    running = defaultdict(dict)         # coin -> {second: (avg, n)} from WS
    books = defaultdict(list)           # ticker -> [(recv_ts, Book)]
    live: dict[str, LiveBook] = {}
    mode = None
    ws_samples = defaultdict(dict)      # ticker -> {second: Book}
    for r in read_records(paths):
        k = r.get("kind")
        if k == "market":
            markets[r["ticker"]] = r
        elif k == "result":
            results[r["ticker"]] = r
        elif k == "spot" and r.get("proxy"):
            mode = mode or "rest"
            available = r["recv_ts"] if r.get("benchmark") == "spot_proxy" else r["t"]
            spot[r["coin"]].add(float(available), float(r["proxy"]))
        elif k == "book":
            books[r["ticker"]].append((r["recv_ts"], Book.from_api({"yes": r["yes"], "no": r["no"]})))
        elif k == "ws":
            mode = "ws"
            m, typ = r["m"].get("msg") or {}, r["m"].get("type")
            if typ == "cfbenchmarks_value":
                coin = CFB_TO_COIN.get(m.get("index_id"))
                if not coin:
                    continue
                try:
                    d = json.loads(m["data"]) if isinstance(m.get("data"), str) else m.get("data") or {}
                    t = float(d.get("time", m.get("received_at"))) / 1000.0
                    spot[coin].add(t, float(d["value"]))
                except (KeyError, ValueError, TypeError):
                    continue
                w = m.get("last_60s_windowed_average_15min")
                if w:
                    running[coin][math.floor(t)] = (float(w["value"]), int(w["window_size"]))
            elif typ in ("orderbook_snapshot", "orderbook_delta"):
                t = m.get("market_ticker")
                lb = live.setdefault(t, LiveBook())
                (lb.snapshot if typ == "orderbook_snapshot" else lb.delta)(m)
                sec = math.floor(r["recv_ts"])
                ws_samples[t][sec] = lb.book()  # state as of the end of that second
    for s in spot.values():
        s.finish()
    for t, secs in ws_samples.items():
        books[t] = [(sec + 0.999, b) for sec, b in sorted(secs.items())]
    return mode or "rest", markets, results, spot, running, books


def panel(paths, size=100, window=60, precision=DIRECT, sigma_lookback=900) -> pd.DataFrame:
    mode, markets, results, spot, running, books = load(paths)
    rows = []
    for ticker, res in results.items():
        meta = markets.get(ticker) or {}
        coin = res.get("coin") or meta.get("coin")
        if not coin or coin not in spot or res.get("result") not in ("yes", "no"):
            continue
        try:
            close = ts(res.get("close_time") or meta["close_time"])
            strike = float(res.get("floor_strike", meta.get("floor_strike")))
            settle = float(res["expiration_value"]) if res.get("expiration_value") not in (None, "") else None
        except (KeyError, TypeError, ValueError):
            continue
        s = spot[coin]
        basis, tracking = 0.0, None
        if mode == "rest":
            open_t = ts(meta["open_time"]) if meta.get("open_time") else close - 900
            pre = s.between(open_t - WINDOW, open_t)
            if len(pre) >= 50:
                basis = sum(pre) / len(pre) - strike        # proxy minus official at the open
            fin = s.between(close - WINDOW, close)
            if settle and len(fin) >= 50:
                tracking = (sum(fin) / len(fin) - basis) - settle
        # sample one book per whole second in the final `window` seconds
        seen = set()
        for recv, book in books.get(ticker, []):
            secs = close - recv
            if secs < 0 or secs > window:
                continue
            sec_key = math.ceil(secs)
            if sec_key in seen:
                continue
            seen.add(sec_key)
            now = recv
            px = s.at(now)
            if px is None:
                continue
            px -= basis
            hist = [v - basis for v in s.between(now - sigma_lookback, now)]
            sigma = sigma_per_second(hist[-sigma_lookback:]) if len(hist) > 60 else float("nan")
            if not sigma or math.isnan(sigma):
                continue
            if mode == "ws" and math.floor(now) in running[coin]:
                avg, n = running[coin][math.floor(now)]
                obs_sum, n_obs = avg * n, n
            else:
                obs = [v - basis for v in s.between(close - WINDOW, now)]
                obs_sum, n_obs = sum(obs), len(obs)
                if secs <= WINDOW:
                    n_obs = min(n_obs, WINDOW)
            p_yes = fair_yes(strike, px, sigma, secs, obs_sum, n_obs if secs <= WINDOW else None)
            side = "yes" if p_yes >= 0.5 else "no"
            p_side = p_yes if side == "yes" else 1 - p_yes
            fill = leading_fill(book, side, size)
            fee = fee_per_contract(fill["vwap"], size, precision=precision) if fill["filled"] >= size else float("nan")
            rows.append({
                "ticker": ticker, "coin": coin, "close": close, "secs_to_close": round(secs, 2),
                "spot": px, "strike": strike, "sigma": sigma, "n_obs": n_obs if secs <= WINDOW else 0,
                "fair_yes": p_yes, "side": side, "fair_side": p_side, "best_ask": fill["best_ask"],
                "ask_size": fill["ask_size"], "no_ask": fill["no_ask"],
                "filled": fill["filled"], "vwap": fill["vwap"], "fee": fee,
                "net_edge": (p_side - fill["vwap"] - fee) if fill["filled"] >= size else float("nan"),
                "result": res["result"], "won": res["result"] == side,
                "settle": settle, "proxy_tracking_err": tracking, "mode": mode,
            })
    return pd.DataFrame(rows)


def summarize(df: pd.DataFrame, edge=0.01) -> tuple[pd.DataFrame, dict]:
    if df.empty:
        return df, {"windows": 0}
    out = []
    for t, g in df.sort_values("secs_to_close", ascending=False).groupby("ticker", sort=False):
        hit = g[g.net_edge >= edge]
        no_ask = g["no_ask"] if "no_ask" in g else pd.Series(False, index=g.index)
        row = {"ticker": t, "coin": g.coin.iloc[0], "result": g.result.iloc[0], "samples": len(g),
               "max_net_edge": g.net_edge.max(), "proxy_tracking_err": g.proxy_tracking_err.iloc[0],
               "no_ask_samples": int(no_ask.sum()), "no_ask_share": float(no_ask.mean())}
        for mark in (60, 30, 10):
            near = g.iloc[(g.secs_to_close - mark).abs().argsort()[:1]]
            row[f"lead_ask_T-{mark}"] = float(near.best_ask.iloc[0]) if len(near) else None
        if len(hit):
            h = hit.iloc[0]
            row.update({"traded": True, "trade_secs": h.secs_to_close, "trade_side": h.side, "trade_vwap": h.vwap,
                        "trade_fee": h.fee, "trade_won": bool(h.won),
                        "pnl_per_contract": (1.0 if h.won else 0.0) - h.vwap - h.fee})
        else:
            row["traded"] = False
        out.append(row)
    w = pd.DataFrame(out)
    tr = w[w.traded.astype(bool)].copy() if "traded" in w else w.iloc[0:0]
    if len(tr):
        tr["trade_won"] = tr.trade_won.astype(bool)
    verdict = {
        "windows": len(w),
        "windows_with_edge": int(len(tr)),
        "share_with_edge": len(tr) / len(w) if len(w) else float("nan"),
        "trades_lost": int((~tr.trade_won).sum()) if len(tr) else 0,
        "loss_rate": float((~tr.trade_won).mean()) if len(tr) else float("nan"),
        "breakeven_loss_rate": float(1 - (tr.trade_vwap + tr.trade_fee).mean()) if len(tr) else float("nan"),
        "mean_pnl_per_contract": float(tr.pnl_per_contract.mean()) if len(tr) else float("nan"),
        "median_abs_proxy_tracking_err": float(w.proxy_tracking_err.abs().median()) if w.proxy_tracking_err.notna().any() else None,
        "no_ask_samples": int(w.no_ask_samples.sum()) if "no_ask_samples" in w else 0,
        "no_ask_share": float(df["no_ask"].mean()) if "no_ask" in df.columns else float("nan"),
        "windows_with_no_ask": int((w.no_ask_samples > 0).sum()) if "no_ask_samples" in w else 0,
        "windows_unfillable": int((w.no_ask_share >= 1).sum()) if "no_ask_share" in w else 0,
    }
    enough = verdict["windows"] >= 500
    kill = (verdict["share_with_edge"] < 0.05) or (len(tr) and verdict["loss_rate"] > verdict["breakeven_loss_rate"])
    if enough:
        verdict["status"] = "KILL" if kill else "PASS"
    else:
        lean = "leaning KILL" if kill else "leaning PASS"
        verdict["status"] = f"INSUFFICIENT SAMPLE ({verdict['windows']} of 500 windows, {lean})"
    return w, verdict


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", help="folder or file(s) of recorder output")
    ap.add_argument("--size", type=float, default=100)
    ap.add_argument("--edge", type=float, default=0.01)
    ap.add_argument("--window", type=int, default=60, help="seconds before close to evaluate")
    ap.add_argument("--out", default=None, help="write panel and summary CSVs with this prefix")
    a = ap.parse_args()
    p = Path(a.path)
    paths = paths_for(p)
    df = panel(paths, size=a.size, window=a.window)
    w, verdict = summarize(df, a.edge)
    pd.set_option("display.width", 200)
    if len(w):
        print(w.to_string(index=False, float_format=lambda x: f"{x:.4f}"))
    print(json.dumps({key: None if isinstance(value, float) and not math.isfinite(value) else value
                      for key, value in verdict.items()}, indent=2, default=float, allow_nan=False))
    if a.out:
        df.to_csv(f"{a.out}_panel.csv", index=False)
        w.to_csv(f"{a.out}_windows.csv", index=False)


if __name__ == "__main__":
    main()
