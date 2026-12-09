"""Holm / Benjamini-Hochberg fixtures and the append-only trial ledger."""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest

from prlib.ledger import HEADER, LedgerError, append_row, write_if_append
from prlib.multiplicity import adjust

REPO = Path(__file__).resolve().parents[1]
LEDGER = REPO / "research" / "trial_ledger.csv"

# Holm-Bonferroni worked example. Sorted p-values 0.005, 0.01, 0.03, 0.04
# are compared with alpha/4, alpha/3, alpha/2, alpha at alpha = 0.05, so only
# 0.005 and 0.01 are rejected. Adjusted p-values are R p.adjust(..., "holm")
# and p.adjust(..., "BH"): Holm 0.03, 0.06, 0.06, 0.02 and BH 0.02, 0.04, 0.04, 0.02.
WIKI_P = [0.01, 0.04, 0.03, 0.005]
WIKI_HOLM = [0.03, 0.06, 0.06, 0.02]
WIKI_BH = [0.02, 0.04, 0.04, 0.02]

# Salvatore S. Mangiafico, R Companion, "Multiple Comparisons", five-p table.
# https://www.rcompanion.org/rcompanion/f_01.html
# Raw 0.001, 0.01, 0.025, 0.05, 0.1.
# Holm 0.005, 0.040, 0.075, 0.100, 0.100.
# BH 0.005, 0.025, 0.04167, 0.0625, 0.100.
RCOMP_P = [0.001, 0.01, 0.025, 0.05, 0.1]
RCOMP_HOLM = [0.005, 0.040, 0.075, 0.100, 0.100]
RCOMP_BH = [0.005, 0.025, 0.041666666666666664, 0.0625, 0.100]


def test_holm_and_bh_match_textbook_outputs():
    holm_adj, holm_reject = adjust(WIKI_P, method="holm", alpha=0.05)
    bh_adj, bh_reject = adjust(WIKI_P, method="fdr_bh", alpha=0.05)
    assert holm_adj.tolist() == pytest.approx(WIKI_HOLM)
    assert bh_adj.tolist() == pytest.approx(WIKI_BH)
    # Step-down Holm rejects the two smallest only. BH rejects the whole family.
    assert holm_reject.tolist() == [True, False, False, True]
    assert bh_reject.tolist() == [True, True, True, True]

    holm_adj, holm_reject = adjust(RCOMP_P, method="holm")
    bh_adj, bh_reject = adjust(RCOMP_P, method="fdr_bh")
    assert holm_adj.tolist() == pytest.approx(RCOMP_HOLM)
    assert bh_adj.tolist() == pytest.approx(RCOMP_BH, rel=1e-12, abs=1e-12)
    assert holm_reject.tolist() == [True, True, False, False, False]
    assert bh_reject.tolist() == [True, True, True, False, False]

    # Holm's raw multipliers 0.09, 0.08, 0.05 are not monotone; the adjusted
    # values are the cummax, all 0.09. BH's step-up rejects every one at 0.05
    # because the largest p-value sits on the k/m * alpha boundary.
    boundary = [0.03, 0.04, 0.05]
    holm_adj, holm_reject = adjust(boundary, method="holm", alpha=0.05)
    bh_adj, bh_reject = adjust(boundary, method="fdr_bh", alpha=0.05)
    assert holm_adj.tolist() == pytest.approx([0.09, 0.09, 0.09])
    assert holm_reject.tolist() == [False, False, False]
    assert bh_adj.tolist() == pytest.approx([0.05, 0.05, 0.05])
    assert bh_reject.tolist() == [True, True, True]

    capped, capped_reject = adjust([0.6, 0.7], method="holm", alpha=0.05)
    assert capped.tolist() == pytest.approx([1.0, 1.0])
    assert capped_reject.tolist() == [False, False]
    capped, _reject = adjust([0.6, 0.7], method="fdr_bh", alpha=0.05)
    assert capped.tolist() == pytest.approx([0.7, 0.7])


def test_adjusted_pvalues_are_monotone_in_raw_p():
    p = np.array([0.05, 0.03, 0.04, 0.04, 0.90, 0.01, 0.20, 0.001])
    order = np.argsort(p, kind="mergesort")
    ranked = p[order]
    holm_raw = ranked * np.arange(ranked.size, 0, -1)
    assert np.any(np.diff(holm_raw) < 0)

    for method in ("holm", "fdr_bh"):
        adjusted, _reject = adjust(p, method=method)
        assert np.all(np.diff(adjusted[order]) >= 0)


def _row(trial_id, **overrides):
    row = {
        "trial_id": trial_id,
        "date_et": "2026-12-09",
        "hypothesis": "fixture",
        "variant": "primary",
        "dataset_tag": "synthetic",
        "n_events": 10,
        "statistic": 1.5,
        "raw_p": 0.04,
        "family": "fixture-family",
        "prereg_tag": "none",
        "status": "recorded",
    }
    row.update(overrides)
    return row


def test_committed_ledger_is_header_only_and_append_only(tmp_path):
    raw = LEDGER.read_bytes()
    assert raw == (HEADER + "\n").encode("ascii")
    assert list(csv.reader(raw.decode("ascii").splitlines())) == [HEADER.split(",")]

    path = tmp_path / "trial_ledger.csv"
    path.write_bytes(raw)
    append_row(path, _row("T1"))
    after_first = path.read_bytes()
    append_row(path, _row("T2", variant="base,quoted", raw_p=0.2))
    after_second = path.read_bytes()

    assert after_first.startswith(raw)
    assert after_second.startswith(after_first)
    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["trial_id"] for row in rows] == ["T1", "T2"]
    assert rows[0]["variant"] == "primary"
    assert rows[0]["n_events"] == "10"
    assert rows[1]["variant"] == "base,quoted"
    assert rows[1]["raw_p"] == "0.2"
    assert after_second.splitlines()[1] == after_first.splitlines()[1]

    lines = after_second.decode().splitlines()
    deleted = (lines[0] + "\n" + lines[2] + "\n").encode()
    with pytest.raises(LedgerError, match="modify or delete"):
        write_if_append(path, deleted)
    assert path.read_bytes() == after_second

    modified = after_second.replace(b"T1", b"T9", 1)
    with pytest.raises(LedgerError, match="modify or delete"):
        write_if_append(path, modified)
    assert path.read_bytes() == after_second

    with pytest.raises(LedgerError, match="modify or delete"):
        write_if_append(path, after_first)
    assert path.read_bytes() == after_second

    dropped = dict(_row("T3"))
    del dropped["raw_p"]
    with pytest.raises(LedgerError):
        append_row(path, dropped)
    assert path.read_bytes() == after_second
