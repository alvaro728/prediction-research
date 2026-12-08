"""The dashboard snapshot regenerates from repo files and covers H1–H19."""
from __future__ import annotations

import csv
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
H_IDS = [f"H{i}" for i in range(1, 20)]


def load_export():
    path = ROOT / "dashboard" / "export_data.py"
    spec = importlib.util.spec_from_file_location("dashboard_export_data", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def export():
    return load_export()


@pytest.fixture(scope="module")
def snap(export):
    return export.build_snapshot()


def test_tone_does_not_invent_a_keep_or_a_called_kill(export):
    assert export.tone_for("Likely dead, but the evidence is thinner") == "warn"
    assert export.tone_for("Likely dead; same scanner caveat") == "warn"
    assert export.tone_for("Dead for crypto only; untested where rules match") == "warn"
    assert export.tone_for("Day-ahead dead; same-day not tested") == "warn"
    assert export.tone_for("Dead as a taker trade, as before") == "kill"
    assert export.tone_for("Dead as written") == "kill"
    assert export.tone_for("Open; the Polymarket kill transfers weakly") == "open"
    assert export.tone_for("Fragile, and the Kalshi number is probably overstated") == "warn"
    assert export.tone_for("New 6 Dec (R1). Not started. Mentions.") == "open"
    assert export.tone_for("Kill-consistent for a VWAP fair value.") == "open"
    assert export.tone_for("") == "open"
    assert "pass" not in {export.tone_for(text) for text in (
        "Likely dead", "Dead as written", "Open", "Not started",
        "Lead, but the interval is probably too narrow",
    )}


def test_regeneration_covers_h1_through_h19(export, snap):
    csv_rows = list(csv.DictReader((ROOT / "research/hypotheses.csv").open(newline="", encoding="utf-8")))
    assert [row["id"] for row in csv_rows] == H_IDS
    assert [row["id"] for row in snap["research"]["hypotheses"]] == H_IDS
    assert [row["id"] for row in snap["research"]["register"]] == H_IDS
    assert snap["research"]["hypotheses_filled"] == 19
    assert snap["research"]["hypotheses_target"] == 19

    by_csv = {row["id"]: row for row in csv_rows}
    for row in snap["research"]["register"]:
        source = by_csv[row["id"]]
        assert row["status"] == source["status"]
        assert row["hypothesis"] == source["hypothesis"]
        assert row["kill_if"] == source["kill_if"]
        assert row["tone"] in {"open", "warn", "kill"}
        basis = row["audit_after"] if row["audit_after"] else row["status"]
        assert row["tone"] == export.tone_for(basis)
        assert row["tag"] == export.lead_tag(basis)

    audit_text = (ROOT / "research/hypothesis_audit.md").read_text(encoding="utf-8").replace("**", "")
    assert [row["id"] for row in snap["audit"]["verdicts"]] == [f"H{i}" for i in range(1, 12)]
    assert snap["audit"]["written"] == "6 December 2026"
    for verdict in snap["audit"]["verdicts"]:
        assert verdict["after"] in audit_text
        assert verdict["before"] in audit_text
        assert verdict["why"] in audit_text
        assert verdict["tone"] == export.tone_for(verdict["after"])
        if "likely dead" in verdict["after"].lower():
            assert verdict["tone"] != "kill"
    for row in snap["research"]["register"]:
        if row["id"] in {f"H{i}" for i in range(12, 20)}:
            assert row["audit_after"] is None
            assert row["status"].startswith("New 6 Dec")

    assert snap["gates"][0]["date"] == "2026-12-20"
    assert snap["gates"][1]["date"] == "2027-01-03"
    assert "3 January 2027" in audit_text
    assert "20 December" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert "github_run" not in snap["scanner"]

    assert not (ROOT / "data/h1").exists()
    assert snap["h1_pretest"]["carried_forward"] is True
    assert snap["h1_pretest"]["source"] == "full pull"
    assert snap["h1_pretest"]["windows"] == 472
    assert "472" in (ROOT / "docs/project-status.md").read_text(encoding="utf-8")

    status = (ROOT / "docs/project-status.md").read_text(encoding="utf-8")
    assert snap["open_items"]
    for item in snap["open_items"]:
        assert item["text"] in status
    assert any("read-only API key" in item["text"] for item in snap["open_items"])

    roadmap = (ROOT / "docs/roadmap.md").read_text(encoding="utf-8").replace("**", "")
    assert [row["id"] for row in snap["roadmap"]["studies"]] == [f"H{i}" for i in range(1, 12)]
    for study in snap["roadmap"]["studies"]:
        assert study["disposition"] in roadmap
    assert "They do not select the next strategy." in snap["roadmap"]["note"]
    for row in snap["research"]["register"]:
        if row["id"] in {f"H{i}" for i in range(1, 12)}:
            assert row["roadmap_disposition"] in roadmap
        else:
            assert row["roadmap_disposition"] is None

    discovery = (ROOT / "research/market_discovery.md").read_text(encoding="utf-8")
    assert snap["discovery"]["recommendation"] == "Run H13 and H12 as the two experiments."
    assert snap["discovery"]["recommendation"].replace("**", "") in discovery.replace("**", "")
    assert snap["discovery"]["categories"]
    assert snap["discovery"]["categories"][0]["category"] == "Sports"
    assert snap["discovery"]["categories"][0]["traded_24h"] in discovery
    assert snap["discovery"]["shortlist"]
    assert len(snap["audit"]["recluster"]) == 2
    for row in snap["audit"]["recluster"]:
        assert row["estimate"] in audit_text
        assert row["by_event"] in audit_text

    assert snap["research"]["survey_filled"] == snap["research"]["survey_rows"] == 40
    survey = next(item for item in snap["workstreams"] if item["n"] == 3)
    assert survey["state"] == "done"
    hypotheses = next(item for item in snap["workstreams"] if item["n"] == 6)
    assert hypotheses["state"] == "done"
    assert "H1–H19" in hypotheses["detail"]
