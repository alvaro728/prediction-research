import json
from pathlib import Path

from scanner.summarize_watch import summarize


def _w(p: Path, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))


def _ts(h, m=0, s=0):
    return f"2026-12-08T{h:02d}:{m:02d}:{s:02d}+00:00"


def test_episode_merge_threshold_and_coverage(tmp_path):
    d = tmp_path / "seg1"
    # 49 hours of passes every 60 s
    passes = []
    for i in range(49 * 60):
        h, m = divmod(i, 60)
        passes.append({"ts": f"2026-12-{8 + h // 24:02d}T{h % 24:02d}:{m:02d}:00+00:00", "seconds": 30})
    _w(d / "passes.jsonl", passes)
    flags = [
        # one H5 episode seen in three consecutive passes, $60 -> qualifies, counts once
        {"ts": _ts(1, 0), "phase": "scan", "kind": "H5_nested", "event_ticker": "E1", "dollars": 60, "edge_per_set": 0.02},
        {"ts": _ts(1, 1), "phase": "scan", "kind": "H5_nested", "event_ticker": "E1", "dollars": 40, "edge_per_set": 0.02},
        {"ts": _ts(1, 2), "phase": "scan", "kind": "H5_nested", "event_ticker": "E1", "dollars": 40, "edge_per_set": 0.02},
        # a second sighting hours later is a new episode, but too small
        {"ts": _ts(5, 0), "phase": "scan", "kind": "H5_nested", "event_ticker": "E1", "dollars": 10, "edge_per_set": 0.02},
        # H4A seen once, big, follow-up says it lasted 4 s -> does not qualify
        {"ts": _ts(2, 0), "phase": "scan", "kind": "H4A_all_no", "event_ticker": "E2", "dollars": 500, "edge_per_set": 0.05},
        {"ts": _ts(2, 0, 6), "phase": "duration", "kind": "H4A_all_no", "event_ticker": "E2", "seconds_at_least": 4.0, "best_dollars": 500},
        # H4B conditional, qualifies
        {"ts": _ts(3, 0), "phase": "scan", "kind": "H4B_all_yes", "event_ticker": "E3", "dollars": 80, "edge_per_set": 0.1},
        {"ts": _ts(3, 1), "phase": "scan", "kind": "H4B_all_yes", "event_ticker": "E3", "dollars": 80, "edge_per_set": 0.1},
    ]
    _w(d / "flags" / "2026-12-08.jsonl", flags)
    r = summarize([d])
    assert r["coverage"]["covered_hours"] > 48
    h5 = r["hypotheses"]["H5"]
    assert h5["riskless_episodes_all"] == 2 and h5["riskless_qualifying"] == 1
    assert h5["verdict"].startswith("kill")
    h4 = r["hypotheses"]["H4"]
    assert h4["riskless_qualifying"] == 0 and h4["conditional_qualifying"] == 1
    assert h4["verdict"].startswith("kill")


def test_short_run_is_not_a_verdict(tmp_path):
    d = tmp_path / "seg"
    _w(d / "passes.jsonl", [{"ts": _ts(0, i), "seconds": 30} for i in range(30)])
    r = summarize([d])
    assert r["hypotheses"]["H4"]["verdict"].startswith("insufficient")
