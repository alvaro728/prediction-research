"""Summarize a scanner watch run against the H4/H5 kill rule.

  python -m scanner.summarize_watch RUN_DIR [RUN_DIR ...] --out summary.json

RUN_DIR holds the output of `scanner.scan watch --out RUN_DIR --pass-log RUN_DIR/passes.jsonl`
(flags/*.jsonl and passes.jsonl). Several directories, one per workflow segment, are merged.

Kill rule (research/hypotheses.csv, H4 and H5): fewer than five a week at $50+
depth lasting 10+ seconds.

How a flag becomes a counted episode
  * Observations of the same (event_ticker, kind) are merged into one episode
    when consecutive sightings are no more than --merge-gap seconds apart
    (default 180, three 60-second passes). A violation that persists across
    passes is one episode, not one per pass.
  * Duration is the larger of (last scan sighting - first scan sighting) and the
    longest follow-up `seconds_at_least` logged inside the episode. Follow-up
    stops after --follow seconds, so long episodes are lower bounds.
  * Size is the best top-of-book dollars seen in the episode (scan or follow).
    This is generous: it does not require $50 and 10 seconds at the same moment.
    A generous count that still falls under five a week is a clean kill.
  * Weekly rate = qualifying episodes / covered hours * 168. Covered hours come
    from passes.jsonl: the sum of gaps between consecutive completed passes,
    with any gap longer than --max-gap seconds treated as not covered.

H4A (buy every NO) and H5 (nested ladder) are riskless if the flag is real.
H4B (buy every YES) is only riskless if the outcome set is exhaustive, so its
episodes are listed for a manual rules check and reported separately.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from collections import defaultdict
from pathlib import Path

RISKLESS = {"H4A_all_no": "H4", "H5_nested": "H5"}
CONDITIONAL = {"H4B_all_yes": "H4"}
KILL_PER_WEEK = 5.0
MIN_DOLLARS = 50.0
MIN_SECONDS = 10.0


def _ts(s: str) -> float:
    return dt.datetime.fromisoformat(s).timestamp()


def load(dirs: list[Path]) -> tuple[list[dict], list[dict]]:
    flags, passes = [], []
    for d in dirs:
        for p in sorted((d / "flags").glob("*.jsonl")) if (d / "flags").exists() else []:
            for line in p.read_text().splitlines():
                if line.strip():
                    flags.append(json.loads(line))
        pl = d / "passes.jsonl"
        if pl.exists():
            for line in pl.read_text().splitlines():
                if line.strip():
                    passes.append(json.loads(line))
    return flags, passes


def coverage(passes: list[dict], max_gap: float) -> dict:
    ok = sorted(_ts(p["ts"]) for p in passes if "error" not in p)
    errors = sum(1 for p in passes if "error" in p)
    if len(ok) < 2:
        return {"passes": len(ok), "errors": errors, "covered_hours": 0.0, "span_hours": 0.0, "long_gaps": 0}
    covered, long_gaps = 0.0, 0
    for a, b in zip(ok, ok[1:]):
        if b - a <= max_gap:
            covered += b - a
        else:
            long_gaps += 1
    secs = [p["seconds"] for p in passes if "seconds" in p]
    return {
        "passes": len(ok), "errors": errors, "covered_hours": round(covered / 3600, 2),
        "span_hours": round((ok[-1] - ok[0]) / 3600, 2), "long_gaps": long_gaps,
        "first_pass": dt.datetime.fromtimestamp(ok[0], dt.timezone.utc).isoformat(),
        "last_pass": dt.datetime.fromtimestamp(ok[-1], dt.timezone.utc).isoformat(),
        "median_pass_seconds": sorted(secs)[len(secs) // 2] if secs else None,
    }


def episodes(flags: list[dict], merge_gap: float) -> list[dict]:
    by_key: dict[tuple, list[dict]] = defaultdict(list)
    for fl in flags:
        by_key[(fl["event_ticker"], fl["kind"])].append(fl)
    out = []
    for (et, kind), obs in by_key.items():
        obs.sort(key=lambda o: _ts(o["ts"]))
        cur = None
        for o in obs:
            t = _ts(o["ts"])
            is_scan = o.get("phase") == "scan"
            if cur is None or t - cur["last_t"] > merge_gap:
                if cur:
                    out.append(cur)
                cur = {"event_ticker": et, "kind": kind, "title": o.get("title", ""), "first_t": t, "last_t": t,
                       "first_scan_t": t if is_scan else None, "last_scan_t": t if is_scan else None,
                       "follow_seconds": 0.0, "best_dollars": 0.0, "best_edge_per_set": 0.0, "sightings": 0,
                       "still_open_at_stop": False}
            cur["last_t"] = t
            if is_scan:
                cur["sightings"] += 1
                cur["first_scan_t"] = cur["first_scan_t"] or t
                cur["last_scan_t"] = t
                cur["best_dollars"] = max(cur["best_dollars"], float(o.get("dollars") or 0))
                cur["best_edge_per_set"] = max(cur["best_edge_per_set"], float(o.get("edge_per_set") or 0))
            else:  # phase == "duration"
                cur["follow_seconds"] = max(cur["follow_seconds"], float(o.get("seconds_at_least") or 0))
                cur["best_dollars"] = max(cur["best_dollars"], float(o.get("best_dollars") or 0))
                cur["still_open_at_stop"] = cur["still_open_at_stop"] or bool(o.get("still_open_at_stop"))
        if cur:
            out.append(cur)
    for e in out:
        span = (e["last_scan_t"] - e["first_scan_t"]) if e["first_scan_t"] is not None else 0.0
        e["duration_seconds"] = round(max(span, e["follow_seconds"]), 1)
        e["first_seen"] = dt.datetime.fromtimestamp(e.pop("first_t"), dt.timezone.utc).isoformat()
        e["last_seen"] = dt.datetime.fromtimestamp(e.pop("last_t"), dt.timezone.utc).isoformat()
        e.pop("first_scan_t"), e.pop("last_scan_t")
        e["qualifies"] = e["best_dollars"] >= MIN_DOLLARS and e["duration_seconds"] >= MIN_SECONDS
    return out


def summarize(dirs: list[Path], merge_gap: float = 180.0, max_gap: float = 300.0) -> dict:
    flags, passes = load(dirs)
    cov = coverage(passes, max_gap)
    eps = episodes(flags, merge_gap)
    hours = cov["covered_hours"]
    res: dict = {"coverage": cov, "rule": f"kill if fewer than {KILL_PER_WEEK:g} a week at ${MIN_DOLLARS:g}+ lasting {MIN_SECONDS:g}+ s",
                 "hypotheses": {}}
    for hyp in ("H4", "H5"):
        kinds = [k for k, h in RISKLESS.items() if h == hyp]
        cond = [k for k, h in CONDITIONAL.items() if h == hyp]
        q = [e for e in eps if e["kind"] in kinds and e["qualifies"]]
        qc = [e for e in eps if e["kind"] in cond and e["qualifies"]]
        rate = q and hours and len(q) / hours * 168 or 0.0
        rate_c = qc and hours and len(qc) / hours * 168 or 0.0
        if hours < 40:
            verdict = "insufficient coverage (needs about 48 covered hours)"
        elif rate >= KILL_PER_WEEK:
            verdict = "keep: riskless flags at or above the rule"
        elif rate + rate_c >= KILL_PER_WEEK:
            verdict = "undecided: only reaches the rule if conditional H4B flags pass a rules check"
        else:
            verdict = "kill: under the rule even counting conditional flags generously"
        res["hypotheses"][hyp] = {
            "riskless_episodes_all": sum(1 for e in eps if e["kind"] in kinds),
            "riskless_qualifying": len(q), "riskless_per_week": round(rate, 2),
            "conditional_episodes_all": sum(1 for e in eps if e["kind"] in cond),
            "conditional_qualifying": len(qc), "conditional_per_week": round(rate_c, 2),
            "verdict": verdict,
            "qualifying": sorted(q + qc, key=lambda e: -e["best_dollars"])[:50],
        }
    return res


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dirs", nargs="+", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--merge-gap", type=float, default=180.0)
    ap.add_argument("--max-gap", type=float, default=300.0)
    a = ap.parse_args()
    res = summarize(a.dirs, a.merge_gap, a.max_gap)
    txt = json.dumps(res, indent=2)
    if a.out:
        a.out.write_text(txt)
    c = res["coverage"]
    print(f"coverage: {c['passes']} passes, {c['covered_hours']} covered h of {c['span_hours']} h span, "
          f"{c['errors']} errors, {c['long_gaps']} gaps > {a.max_gap:g}s")
    for h, r in res["hypotheses"].items():
        print(f"{h}: riskless {r['riskless_qualifying']} qualifying ({r['riskless_per_week']}/wk), "
              f"conditional {r['conditional_qualifying']} ({r['conditional_per_week']}/wk) -> {r['verdict']}")


if __name__ == "__main__":
    main()
