"""Build the dashboard's data snapshot from the repo's data and research files.

  python3 dashboard/export_data.py            # writes dashboard/client/src/data/snapshot.json

Uses the full local pulls in data/h1 and data/h2 when present (git-ignored),
otherwise the committed samples. Every number in the dashboard comes from here.
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from prlib.fees import CENT, DIRECT, breakeven, maker_fee, taker_fee  # noqa: E402
from recorder.analyze import panel, summarize  # noqa: E402

OUT = ROOT / "dashboard/client/src/data/snapshot.json"
rng = np.random.default_rng(7)


def cluster_ci(df, value, weight, cluster, n=2000):
    n = 2000  # same draws everywhere
    rng = np.random.default_rng(7)  # fresh per call so figures match the notebooks
    g = df.groupby(cluster).apply(lambda x: pd.Series({"v": (x[value] * x[weight]).sum(), "w": x[weight].sum()}),
                                  include_groups=False)
    v, w = g.v.to_numpy(), g.w.to_numpy()
    if len(v) < 2:
        return (None, None)
    idx = rng.integers(0, len(v), size=(n, len(v)))
    est = v[idx].sum(1) / w[idx].sum(1)
    lo, hi = np.percentile(est, [2.5, 97.5])
    return (float(lo), float(hi))


def r(x, d=4):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return None
    return round(float(x), d)


def records(df: pd.DataFrame) -> list[dict]:
    out = []
    for rec in df.to_dict("records"):
        out.append({k: (r(v) if isinstance(v, (float, np.floating)) else (int(v) if isinstance(v, (np.integer,)) else v))
                    for k, v in rec.items()})
    return out


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def section_body(text: str, heading_prefix: str) -> str:
    match = re.search(rf"^## {re.escape(heading_prefix)}.*$", text, re.M)
    if not match:
        return ""
    rest = text[match.end():]
    nxt = re.search(r"^## ", rest, re.M)
    return rest[: nxt.start()] if nxt else rest


def numbered_items(body: str) -> list[dict]:
    return [{"n": int(m.group(1)), "text": m.group(2).strip()}
            for m in re.finditer(r"^(\d+)\.\s+(.+)$", body, re.M)]


def bullet_items(body: str) -> list[str]:
    return [line[2:].strip() for line in body.splitlines() if line.startswith("- ")]


def markdown_tables(text: str) -> list[list[dict]]:
    """Parse GitHub-style tables. Cells are stripped of bold markers and kept otherwise verbatim."""
    lines = text.splitlines()
    tables: list[list[dict]] = []
    i = 0
    sep_re = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?$")
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("|") and i + 1 < len(lines) and sep_re.match(lines[i + 1].strip()):
            headers = [cell.strip() for cell in line.strip().strip("|").split("|")]
            i += 2
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [cell.strip().replace("**", "") for cell in lines[i].strip().strip("|").split("|")]
                if len(cells) < len(headers):
                    cells += [""] * (len(headers) - len(cells))
                rows.append({headers[j]: cells[j] for j in range(len(headers))})
                i += 1
            tables.append(rows)
            continue
        i += 1
    return tables


def first_table(text: str, required: tuple[str, ...]) -> list[dict]:
    for rows in markdown_tables(text):
        if rows and all(name in rows[0] for name in required):
            return rows
    return []


def tone_for(text: str) -> str:
    """Map source wording onto a chip tone.

    The words come from the audit or the CSV status. "Likely dead", a partial
    kill, and anything the text does not call dead stay off the kill tone.
    This never returns a pass: the repo has not recorded a keep.
    """
    a = (text or "").lower()
    if "likely dead" in a:
        return "warn"
    if "not started" in a or "feasibility check" in a or "start recording" in a:
        return "open"
    if "untested" in a or "not tested" in a:
        return "warn" if "dead" in a else "open"
    if "dead for" in a and "only" in a:
        return "warn"
    if re.search(r"\bdead\b", a):
        return "kill"
    if "fragile" in a or re.search(r"\blead\b", a):
        return "warn"
    if "reopen" in a or re.search(r"\bopen\b", a):
        return "open"
    return "open"


def lead_tag(text: str) -> str:
    """First clause of a status or audit sentence, without adding words."""
    raw = (text or "").replace("**", "").strip()
    raw = re.sub(r"^New \d{1,2} \w+ \(R\d+\)\.\s*", "", raw)
    raw = re.split(r";", raw, maxsplit=1)[0].strip()
    raw = re.split(r"\.\s+", raw, maxsplit=1)[0].strip()
    if "," in raw:
        head = raw.split(",", 1)[0].strip()
        if len(head) <= 32:
            raw = head
    return raw.rstrip(".")


def load_audit() -> dict:
    path = ROOT / "research/hypothesis_audit.md"
    text = _read_text(path)
    written = re.search(r"^Written (\d{1,2} \w+ \d{4})", text, re.M)
    verdicts = []
    for row in first_table(text, ("H", "Before audit", "After audit", "Why it changed or held")):
        label = re.match(r"(H\d+)\s*(.*)", row["H"].strip())
        if not label:
            continue
        after = row["After audit"].strip()
        verdicts.append({
            "id": label.group(1),
            "name": label.group(2).strip(),
            "before": row["Before audit"].strip(),
            "after": after,
            "why": row["Why it changed or held"].strip(),
            "tone": tone_for(after),
            "tag": lead_tag(after),
        })
    recluster = []
    for row in first_table(text, ("Test", "Estimate", "By market", "By event", "By series")):
        recluster.append({
            "test": row["Test"],
            "estimate": row["Estimate"],
            "by_market": row["By market"],
            "by_event": row["By event"],
            "by_series": row["By series"],
        })
    return {
        "source": "research/hypothesis_audit.md",
        "written": written.group(1) if written else "",
        "verdicts": verdicts,
        "recluster": recluster,
        "before_gate1": bullet_items(section_body(text, "What to do before Gate 1")),
    }


def load_discovery() -> dict:
    path = ROOT / "research/market_discovery.md"
    text = _read_text(path)
    title = text.splitlines()[0]
    written = re.search(r"\((\d{1,2} \w+ \d{4})\)", title)
    categories = []
    for row in first_table(text, ("Category", "$ traded, 24h", "Median spread")):
        categories.append({
            "category": row["Category"],
            "series": row.get("Series", ""),
            "markets": row.get("Markets", ""),
            "two_sided": row.get("Two-sided", ""),
            "traded_24h": row["$ traded, 24h"],
            "open_interest": row.get("Open interest", ""),
            "median_spread": row["Median spread"],
            "maker_fee_markets": row.get("Maker-fee markets", ""),
        })
    shortlist = [{
        "rank": row["Rank"],
        "idea": row["Idea"],
        "cost": row["Cost"],
        "why": row["Why it ranks here"],
    } for row in first_table(text, ("Rank", "Idea", "Cost", "Why it ranks here"))]
    recommendation = re.search(r"^Run \*\*H13\*\* and \*\*H12\*\* as the two experiments\.$", text, re.M)
    return {
        "source": "research/market_discovery.md",
        "written": written.group(1) if written else "",
        "categories": categories,
        "shortlist": shortlist,
        "recommendation": "Run H13 and H12 as the two experiments." if recommendation else "",
    }


def load_roadmap() -> dict:
    path = ROOT / "docs/roadmap.md"
    text = _read_text(path)
    note = re.search(r"These are inherited results and screening judgments\.[^\n]*", text)
    scope = re.search(r"\*\*Current scope:\*\*\s*(.+)", text)
    studies = []
    for row in first_table(text, ("Study", "Evidence and next disposition")):
        label = re.match(r"(H\d+)\s*·\s*(.*)", row["Study"].strip())
        if not label:
            continue
        studies.append({
            "id": label.group(1),
            "name": label.group(2).strip(),
            "disposition": row["Evidence and next disposition"].strip(),
        })
    return {
        "source": "docs/roadmap.md",
        "note": note.group(0).strip() if note else "",
        "current_scope": scope.group(1).strip() if scope else "",
        "studies": studies,
    }


def load_open_items() -> list[dict]:
    text = _read_text(ROOT / "docs/project-status.md")
    return numbered_items(section_body(text, "Open items"))


def load_gates() -> list[dict]:
    """Month-one gates from the README table, with years the repo states.

    Gate 2's year is the audit's "3 January 2027". Gate 1 is "20 December" in
    the README while project-status is dated December 2026, so that gate is 2026.
    """
    readme = _read_text(ROOT / "README.md")
    audit = _read_text(ROOT / "research/hypothesis_audit.md")
    status = _read_text(ROOT / "docs/project-status.md")
    rows = []
    for match in re.finditer(r"^\|\s*(Gate [12])\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|", readme, re.M):
        rows.append({"id": match.group(1), "label": match.group(2).strip(), "needs": match.group(3).strip()})
    if [row["id"] for row in rows] != ["Gate 1", "Gate 2"]:
        raise RuntimeError("README gate table did not parse as Gate 1 then Gate 2")
    if "20 December" not in rows[0]["label"] or "3 January" not in rows[1]["label"]:
        raise RuntimeError("README gate dates changed; regeneration will not guess a year")
    if "3 January 2027" not in audit:
        raise RuntimeError("hypothesis_audit.md does not state Gate 2 as 3 January 2027")
    if "December 2026" not in status:
        raise RuntimeError("project-status.md is not dated December 2026")
    rows[0]["date"] = "2026-12-20"
    rows[1]["date"] = "2027-01-03"
    return rows


def build_register(hypotheses: list[dict], audit: dict, roadmap: dict) -> list[dict]:
    by_audit = {row["id"]: row for row in audit["verdicts"]}
    by_roadmap = {row["id"]: row for row in roadmap["studies"]}
    register = []
    for hypothesis in hypotheses:
        reviewed = by_audit.get(hypothesis["id"])
        basis = reviewed["after"] if reviewed else (hypothesis.get("status") or "")
        road = by_roadmap.get(hypothesis["id"])
        register.append({
            "id": hypothesis["id"],
            "hypothesis": hypothesis.get("hypothesis") or "",
            "comes_from": hypothesis.get("comes_from") or "",
            "test": hypothesis.get("test") or "",
            "kill_if": hypothesis.get("kill_if") or "",
            "code": hypothesis.get("code") or "",
            "status": hypothesis.get("status") or "",
            "owner": hypothesis.get("owner") or "",
            "priority": hypothesis.get("priority") or "",
            "audit_before": reviewed["before"] if reviewed else None,
            "audit_after": reviewed["after"] if reviewed else None,
            "audit_why": reviewed["why"] if reviewed else None,
            "roadmap_disposition": road["disposition"] if road else None,
            "tone": tone_for(basis),
            "tag": lead_tag(basis) if basis.strip() else "",
        })
    return register


# ----------------------------------------------------------------- H1 pre-test
def h1_pretest() -> dict:
    mp, tp = ROOT / "data/h1/btc15m_markets.csv.gz", ROOT / "data/h1/btc15m_trades_last60.csv.gz"
    source = "full pull"
    if not tp.exists():
        previous = _read_json(OUT).get("h1_pretest") or {}
        # The full pull is gitignored. Replacing it with the one-day sample would
        # drop the 472-window figures already published from that pull.
        if previous.get("source") == "full pull" and previous.get("windows"):
            kept = dict(previous)
            kept["carried_forward"] = True
            kept["carry_note"] = (
                "data/h1 is not in this checkout (gitignored). These figures are the last "
                "snapshot built from the full pull, kept so regeneration does not replace "
                "them with the one-day sample."
            )
            return kept
        mp, tp = ROOT / "data/samples/h1/btc15m_markets.csv.gz", ROOT / "data/samples/h1/btc15m_trades_last60_sample.csv.gz"
        source = "committed one-day sample"
    m = pd.read_csv(mp)
    m["close_time"] = pd.to_datetime(m.close_time, format="ISO8601", utc=True)
    t = pd.read_csv(tp)
    t["created_time"] = pd.to_datetime(t.created_time, format="ISO8601", utc=True)
    t = t.merge(m[["ticker", "close_time", "result"]], on="ticker")
    t["secs_to_close"] = (t.close_time - t.created_time).dt.total_seconds()
    t = t[(t.secs_to_close >= 0) & (t.secs_to_close <= 60)]
    t["taker_price"] = np.where(t.taker_side == "yes", t.yes_price, t.no_price)
    t["taker_won"] = t.taker_side == t.result
    c = t["count"].clip(lower=1e-9)
    # vectorised taker fee with direct-member rounding, per contract
    raw = 0.07 * c * t.taker_price * (1 - t.taker_price)
    t["fee_pc"] = (np.ceil(raw / DIRECT - 1e-9) * DIRECT) / c
    t["taker_pnl"] = t.taker_won.astype(float) - t.taker_price - t.fee_pc
    fav = t[t.taker_price >= 0.90].copy()

    def summ(g):
        w = g["count"]
        lo, hi = cluster_ci(g, "taker_pnl", "count", "ticker")
        return {"windows": int(g.ticker.nunique()), "contracts": r(w.sum(), 0),
                "avg_price": r(np.average(g.taker_price, weights=w)), "avg_fee": r(np.average(g.fee_pc, weights=w), 5),
                "win_rate": r(np.average(g.taker_won, weights=w)),
                "windows_with_loss": int(g[~g.taker_won].ticker.nunique()),
                "pnl_c": r(100 * np.average(g.taker_pnl, weights=w), 3),
                "ci_low_c": r(lo * 100 if lo is not None else None, 3), "ci_high_c": r(hi * 100 if hi is not None else None, 3)}

    bins = [0.90, 0.95, 0.97, 0.98, 0.99, 0.995, 1.0001]
    labels = ["90-95c", "95-97c", "97-98c", "98-99c", "99-99.5c", "99.5c+"]
    fav["bucket"] = pd.cut(fav.taker_price, bins, right=False, labels=labels)
    by_price = []
    for lab, g in fav.groupby("bucket", observed=True):
        s = summ(g)
        s["bucket"] = str(lab)
        s["breakeven"] = r(s["avg_price"] + s["avg_fee"], 5)
        by_price.append(s)
    fav["timing"] = pd.cut(fav.secs_to_close, [-0.01, 10, 30, 60], labels=["last 10s", "10-30s", "30-60s"])
    by_time = []
    for lab, g in fav.groupby("timing", observed=True):
        s = summ(g)
        s["timing"] = str(lab)
        by_time.append(s)
    # daily P&L, to show how a few reversals decide the sign
    fav["day"] = fav.close_time.dt.strftime("%Y-%m-%d")
    daily = []
    for d, g in fav.groupby("day"):
        w = g["count"]
        daily.append({"day": d, "windows": int(g.ticker.nunique()), "pnl_c": r(100 * np.average(g.taker_pnl, weights=w), 3),
                      "losses": int(g[~g.taker_won].ticker.nunique())})
    return {"source": source, "carried_forward": False, "windows": int(m.ticker.nunique()),
            "first_close": m.close_time.min().isoformat(), "last_close": m.close_time.max().isoformat(),
            "trades": int(len(t)), "contracts": r(t["count"].sum(), 0),
            "overall": summ(fav), "by_price": by_price, "by_time": by_time, "daily": daily}


# ----------------------------------------------------------------- H1 recorder
def h1_recorder() -> dict:
    data = ROOT / "data/raw/h1"
    if not any(data.glob("*.jsonl*")):
        data = ROOT / "data/samples/h1_live"
    paths = sorted(data.glob("*.jsonl*"))
    df = panel(paths, size=100, window=60)
    w, verdict = summarize(df, edge=0.01)
    cols = ["ticker", "coin", "result", "samples", "lead_ask_T-60", "lead_ask_T-30", "lead_ask_T-10",
            "max_net_edge", "traded", "trade_side", "trade_vwap", "trade_fee", "pnl_per_contract", "proxy_tracking_err"]
    w = w[[c for c in cols if c in w]].copy()
    w["close"] = w.ticker.str.extract(r"-(\d{2}[A-Z]{3}\d{2})(\d{4})-")[1]
    w = w.sort_values("ticker")
    series = {}
    if len(df) and df.net_edge.notna().any():
        tk = df.groupby("ticker").net_edge.max().idxmax()
        g = df[df.ticker == tk].sort_values("secs_to_close", ascending=False)
        series = {"ticker": tk, "points": records(pd.DataFrame({
            "s": g.secs_to_close.round(1), "fair": g.fair_side, "cost": g.vwap + g.fee, "edge": g.net_edge}))}
    verdict = {k: (r(v) if isinstance(v, float) else v) for k, v in verdict.items()}
    return {"source": str(data.relative_to(ROOT)), "verdict": verdict,
            "windows": records(w.rename(columns={"lead_ask_T-60": "ask60", "lead_ask_T-30": "ask30", "lead_ask_T-10": "ask10"})),
            "best_window": series}


# ----------------------------------------------------------------- H2 / H3
def h2_h3() -> dict:
    m = pd.read_csv(ROOT / "data/h2/markets.csv.gz")
    t = pd.read_csv(ROOT / "data/h2/trades.csv.gz")
    t = t.merge(m[["ticker", "result", "category", "series_ticker", "fee_type", "fee_multiplier"]], on="ticker")
    t["category"] = t.category.fillna("Unknown")
    t["yes_won"] = (t.result == "yes").astype(float)
    t["taker_price"] = np.where(t.taker_side == "yes", t.yes_price, t.no_price)
    t["taker_won"] = (t.taker_side == t.result).astype(float)
    mult = t.fee_multiplier.fillna(1.0).astype(float)
    maker_mult = np.where(t.fee_type.fillna("").str.contains("maker"), mult, 0.0)
    c = t["count"].clip(lower=1e-9)
    t["taker_fee_pc"] = [taker_fee(p, n, mm, DIRECT) / n for p, n, mm in zip(t.taker_price, c, mult)]
    t["maker_fee_pc"] = [maker_fee(p, n, mm, DIRECT) / n for p, n, mm in zip(1 - t.taker_price, c, maker_mult)]
    t["taker_pnl"] = t.taker_won - t.taker_price - t.taker_fee_pc
    t["maker_pnl"] = t.taker_price - t.taker_won - t.maker_fee_pc

    edges = [0, 0.02, 0.05, 0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90, 0.95, 0.98, 1.0001]
    labs = ["0-2", "2-5", "5-10", "10-20", "20-30", "30-40", "40-50", "50-60", "60-70", "70-80", "80-90", "90-95", "95-98", "98-100"]
    t["yb"] = pd.cut(t.yes_price, edges, right=False, labels=labs)
    calib = []
    for lab, g in t.groupby("yb", observed=True):
        w = g["count"]
        lo, hi = cluster_ci(g, "yes_won", "count", "ticker", n=300)
        p, y = np.average(g.yes_price, weights=w), np.average(g.yes_won, weights=w)
        calib.append({"bucket": str(lab), "markets": int(g.ticker.nunique()), "contracts": r(w.sum(), 0),
                      "price": r(p), "yes_rate": r(y), "ci_low": r(lo), "ci_high": r(hi), "gap_c": r(100 * (p - y), 2)})

    low = t[t.yes_price < 0.10]

    def h2(g):
        w = g["count"]
        p, y = np.average(g.yes_price, weights=w), np.average(g.yes_won, weights=w)
        lo, hi = cluster_ci(g, "yes_won", "count", "ticker", n=300)
        return {"markets": int(g.ticker.nunique()), "contracts": r(w.sum(), 0), "price_c": r(100 * p, 2),
                "yes_rate_c": r(100 * y, 2), "gap_c": r(100 * (p - y), 2),
                "gap_low_c": r(100 * (p - hi), 2) if hi is not None else None,
                "gap_high_c": r(100 * (p - lo), 2) if lo is not None else None,
                "fee_c": r(taker_fee(1 - p, 100, 1, DIRECT), 3)}

    # half-spread from the latest scanner snapshot, open markets with YES ask under 10c
    half = {}
    half_all = None
    snaps = sorted((ROOT / "data/snapshots").glob("*/markets_*.csv.gz"))
    if snaps:
        s = pd.read_csv(snaps[-1])
        s = s[(s.yes_ask > 0) & (s.yes_ask < 0.10) & (s.yes_bid > 0)]
        half_all = r(s.spread.median() / 2 * 100, 2)
        half = {k: r(v / 2 * 100, 2) for k, v in s.groupby("category").spread.median().items()}
    h2_all = h2(low)
    h2_all["half_spread_c"] = half_all
    h2_cat = []
    for cat, g in low.groupby("category"):
        row = h2(g)
        row["category"] = cat
        row["half_spread_c"] = half.get(cat)
        h2_cat.append(row)
    h2_cat.sort(key=lambda x: -x["contracts"])

    def mt(g):
        w = g["count"]
        lo, hi = cluster_ci(g, "maker_pnl", "count", "ticker", n=300)
        return {"markets": int(g.ticker.nunique()), "contracts": r(w.sum(), 0),
                "taker_pnl_c": r(100 * np.average(g.taker_pnl, weights=w), 2),
                "maker_pnl_c": r(100 * np.average(g.maker_pnl, weights=w), 2),
                "ci_low_c": r(100 * lo, 2) if lo is not None else None, "ci_high_c": r(100 * hi, 2) if hi is not None else None}

    t["tb"] = pd.cut(t.taker_price, edges, right=False, labels=labs)
    mt_price = []
    for lab, g in t.groupby("tb", observed=True):
        row = mt(g)
        row["bucket"] = str(lab)
        mt_price.append(row)
    nolong = t[(t.taker_side == "yes") & (t.yes_price < 0.10)]
    nl_cat = []
    for cat, g in nolong.groupby("category"):
        row = mt(g)
        row["category"] = cat
        nl_cat.append(row)
    nl_cat.sort(key=lambda x: -x["contracts"])
    cats = (t.groupby("category").agg(markets=("ticker", "nunique"), contracts=("count", "sum"))
            .sort_values("contracts", ascending=False).reset_index())
    return {"markets": int(t.ticker.nunique()), "series": int(t.series_ticker.nunique()), "trades": int(len(t)),
            "contracts": r(t["count"].sum(), 0), "categories": records(cats),
            "calibration": calib, "h2": h2_all, "h2_by_category": h2_cat,
            "h3_all": mt(t), "h3_by_price": mt_price, "h3_longshot": mt(nolong), "h3_longshot_by_category": nl_cat,
            "snapshot": snaps[-1].name if snaps else None}


# ----------------------------------------------------------------- scanner
def scanner() -> dict:
    snaps = sorted((ROOT / "data/snapshots").glob("*/markets_*.csv.gz"))
    s = pd.read_csv(snaps[-1]) if snaps else pd.DataFrame()
    flags = []
    for p in sorted((ROOT / "data/flags").glob("*.jsonl")):
        for line in open(p):
            d = json.loads(line)
            if d.get("phase", "scan") != "scan":
                continue
            flags.append({"ts": d["ts"], "kind": d["kind"], "event": d.get("event_ticker"), "title": d.get("title"),
                          "edge": r(d.get("edge_per_set")), "sets": r(d.get("max_sets"), 2), "dollars": r(d.get("dollars"), 2),
                          "legs": len(d.get("legs", [])), "note": d.get("note")})
    flags.sort(key=lambda f: -(f["dollars"] or 0))
    by_kind = pd.Series([f["kind"] for f in flags]).value_counts().to_dict() if flags else {}
    cat = (s.groupby("category").agg(markets=("ticker", "count"), events=("event_ticker", "nunique"))
           .sort_values("markets", ascending=False).reset_index()) if len(s) else pd.DataFrame()
    two_sided = int(((s.yes_bid > 0) & (s.yes_ask > 0) & (s.yes_ask < 1)).sum()) if len(s) else 0
    return {"snapshot": snaps[-1].name if snaps else None, "snapshot_ts": s.snap_ts.iloc[0] if len(s) else None,
            "markets": int(len(s)), "events": int(s.event_ticker.nunique()) if len(s) else 0,
            "two_sided": two_sided, "by_category": records(cat), "flags_by_kind": by_kind,
            "riskless": [f for f in flags if f["kind"] in ("H4A_all_no", "H5_nested")],
            "conditional_top": [f for f in flags if f["kind"] == "H4B_all_yes"][:25],
            "conditional_count": sum(1 for f in flags if f["kind"] == "H4B_all_yes")}


# ----------------------------------------------------------------- fees
def fees() -> dict:
    rows = []
    for p in (0.50, 0.90, 0.95, 0.97, 0.98, 0.99):
        for prec, name in ((CENT, "cent"), (DIRECT, "direct")):
            b = breakeven(p, 100, prec)
            rows.append({"price": p, "rounding": name, "fee_per_100": r(b["fee_per_100"]),
                         "net_win_c": r(b["net_win_per_contract"] * 100, 3), "breakeven_pct": r(b["breakeven_prob"] * 100, 3),
                         "wins_per_loss": b["wins_to_cover_one_loss"]})
    curve = [{"p": round(p, 3), "taker_c": r(100 * 0.07 * p * (1 - p), 3), "maker_c": r(100 * 0.0175 * p * (1 - p), 3)}
             for p in np.arange(0.01, 1.0, 0.01)]
    return {"table": rows, "curve": curve,
            "series": [
                {"series": "KXBTC15M, KXETH15M, KXSOL15M", "fee_type": "quadratic", "taker": 1, "maker": 0, "used_by": "H1"},
                {"series": "KXCPI, KXFED, KXPAYROLLS, KXU3, KXGDP", "fee_type": "quadratic_with_maker_fees", "taker": 1, "maker": 1, "used_by": "H3, H7"},
                {"series": "Major sports (KXNFLGAME, KXNBA, KXMLBGAME)", "fee_type": "quadratic_with_maker_fees", "taker": 1, "maker": 1, "used_by": "H2, H3"},
                {"series": "KXMVE combos", "fee_type": "quadratic", "taker": 2, "maker": 0, "used_by": "excluded"},
            ]}


# ----------------------------------------------------------------- research tables
def research() -> dict:
    hyps = list(csv.DictReader(open(ROOT / "research/hypotheses.csv", newline="", encoding="utf-8")))
    survey = list(csv.DictReader(open(ROOT / "research/market_survey.csv", newline="", encoding="utf-8")))
    filled = [x for x in survey if (x.get("ticker") or "").strip()]
    by_owner = {}
    for x in survey:
        o = x.get("owner") or "?"
        by_owner.setdefault(o, {"rows": 0, "filled": 0})
        by_owner[o]["rows"] += 1
        by_owner[o]["filled"] += 1 if (x.get("ticker") or "").strip() else 0
    papers = []
    for p in sorted((ROOT / "papers").glob("*.md")):
        if p.name == "README.md":
            continue
        txt = p.read_text(encoding="utf-8")
        title = txt.splitlines()[0].lstrip("# ").strip()
        link = re.search(r"^Link:\s*(\S+)", txt, re.M)
        status = re.search(r"^Status:\s*(.+)$", txt, re.M)
        reader = re.search(r"^Read by:\s*(.+)$", txt, re.M)
        papers.append({"slug": p.stem, "title": title, "link": link.group(1) if link else None,
                       "status": status.group(1).strip() if status else "", "read_by": (reader.group(1).strip() if reader else "_")})
    hyp_filled = sum(1 for h in hyps if (h["hypothesis"] or "").strip())
    return {"hypotheses": hyps, "hypotheses_filled": hyp_filled, "hypotheses_target": len(hyps),
            "survey_rows": len(survey), "survey_filled": len(filled), "survey_by_owner": by_owner, "papers": papers,
            "papers_checked": sum(1 for p in papers if "not yet checked" not in p["status"])}


def _workstreams(res: dict, status_doc: str, recorder_windows: int, recorder_source: str) -> list[dict]:
    survey_done = res["survey_rows"] > 0 and res["survey_filled"] == res["survey_rows"] and "40 of 40" in status_doc
    if survey_done:
        survey_state = "done"
    elif res["survey_filled"] == 0:
        survey_state = "todo"
    else:
        survey_state = "active"
    ids = [h["id"] for h in res["hypotheses"]]
    span = ""
    if ids and ids == [f"H{i}" for i in range(1, len(ids) + 1)]:
        span = f" (H1–H{len(ids)})"
    if res["hypotheses_target"] and res["hypotheses_filled"] == res["hypotheses_target"] and res["hypotheses_filled"] >= 15:
        hyp_state = "done"
    elif res["hypotheses_filled"] == 0:
        hyp_state = "todo"
    else:
        hyp_state = "active"
    return [
        {"n": 1, "name": "Workspace repo", "owner": "Hugo", "state": "done", "detail": "Private repo, tests and daily scan on GitHub"},
        {"n": 2, "name": "Mechanics note", "owner": "Alvaro", "state": "done", "detail": "Fees, rounding, settlement; fee question answered"},
        {"n": 3, "name": "Market survey", "owner": "Both", "state": survey_state,
         "detail": f"{res['survey_filled']} of {res['survey_rows']} rows filled"},
        {"n": 4, "name": "Data inventory", "owner": "Alvaro", "state": "done", "detail": "research/data_sources.md"},
        {"n": 5, "name": "Literature notes", "owner": "Both", "state": "active",
         "detail": f"{len(res['papers'])} notes seeded, {res['papers_checked']} checked against the paper"},
        {"n": 6, "name": "Hypothesis database", "owner": "Both", "state": hyp_state,
         "detail": f"{res['hypotheses_filled']} of {res['hypotheses_target']} rows written{span}"},
        {"n": 7, "name": "Scanner and recorder", "owner": "Hugo", "state": "active",
         "detail": f"Built; recorder {recorder_windows} of 500 windows in {recorder_source}"},
    ]


def build_snapshot() -> dict:
    """Assemble the dashboard snapshot from repo files. Does not write it."""
    status_doc = _read_text(ROOT / "docs/project-status.md")
    updated = re.search(r"^Last updated ([^.]+)\.", status_doc, re.M)
    res = research()
    audit = load_audit()
    roadmap = load_roadmap()
    res["register"] = build_register(res["hypotheses"], audit, roadmap)
    recorder = h1_recorder()
    return {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "plan_date": "2026-12-03",
        "status_as_of": updated.group(1) if updated else "",
        "gates": load_gates(),
        "workstreams": _workstreams(res, status_doc, recorder["verdict"].get("windows", 0), recorder["source"]),
        "open_items": load_open_items(),
        "audit": audit,
        "discovery": load_discovery(),
        "roadmap": roadmap,
        "research": res,
        "fees": fees(),
        "h1_pretest": h1_pretest(),
        "h1_recorder": recorder,
        "h2_h3": h2_h3(),
        "scanner": scanner(),
        "generated_from": [
            "research/hypotheses.csv",
            "research/hypothesis_audit.md",
            "research/market_discovery.md",
            "research/market_survey.csv",
            "docs/project-status.md",
            "docs/roadmap.md",
            "README.md",
            "data/snapshots",
            "data/flags",
        ],
        "sources": {
            "fee_schedule": "https://kalshi.com/docs/kalshi-fee-schedule.pdf",
            "fee_rounding": "https://docs.kalshi.com/getting_started/fee_rounding",
            "crypto_help": "https://help.kalshi.com/markets/popular-markets/crypto-markets",
            "historical": "https://docs.kalshi.com/getting_started/historical_data",
            "websockets": "https://docs.kalshi.com/getting_started/quick_start_websockets",
            "cfb_feed": "https://docs.kalshi.com/websockets/cfbenchmarks-value",
            "repo": "https://github.com/alvaro728/prediction-research",
        },
    }


def main() -> None:
    snap = build_snapshot()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(snap, separators=(",", ":"), default=str))
    ids = [h["id"] for h in snap["research"]["hypotheses"]]
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size / 1024:.0f} KB); hypotheses {ids[0]}–{ids[-1]} ({len(ids)})")


if __name__ == "__main__":
    main()
