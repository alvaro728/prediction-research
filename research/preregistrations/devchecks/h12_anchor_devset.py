"""H12 A1 entry-anchor check on the dev set only (events settled before the 7 Oct 2026 cutoff).

The dev set "may be inspected freely" (H12.md section 2). Nothing here reads holdout R
or P. Outcomes are used only to drop void/scalar markets, never to group or compare.

  PYTHONPATH=. python research/preregistrations/devchecks/h12_anchor_devset.py
"""
import collections
import datetime as dt
import re
from zoneinfo import ZoneInfo

from prlib.kalshi import Kalshi, KalshiError

NY = ZoneInfo("America/New_York")
MON = {m: i for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}


def P(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def q(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))]


def main():
    k = Kalshi()
    rows = []
    for s in k.series_list(category="Mentions"):
        try:
            rows += list(k.historical_markets(series_ticker=s["ticker"], max_pages=3))
        except KalshiError:
            continue
    ev = collections.defaultdict(list)
    for m in rows:
        if "DURATION" in m["ticker"] or m.get("result") not in ("yes", "no"):
            continue
        ev[m["event_ticker"]].append(m)
    print(f"dev events {len(ev)}, markets {sum(map(len, ev.values()))}")
    spread, early, dated, inside = [], [], 0, 0
    for et, ms in ev.items():
        c = [P(m["close_time"]) for m in ms]
        spread.append((max(c) - min(c)).total_seconds() / 3600)
        early += [(max(c) - x).total_seconds() > 600 for x in c]
        g = re.search(r"-(\d{2})([A-Z]{3})(\d{2})$", et)
        if g:
            dated += 1
            d0 = dt.datetime(2000 + int(g[1]), MON[g[2]], int(g[3]), tzinfo=NY)
            inside += min(c) >= d0 and max(c) <= d0 + dt.timedelta(hours=30)
    print(f"markets closing >10 min before their event's latest close: {sum(early) / len(early):.1%}")
    print(f"events with a full YYMONDD code: {dated}; all closes inside [code date 00:00 ET, +30h]: {inside / dated:.0%}")
    print("within-event close spread, hours: " + ", ".join(f"p{int(p * 100)} {q(spread, p):.2f}" for p in (.5, .75, .9, .95, .99)))


if __name__ == "__main__":
    main()
