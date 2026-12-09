"""Holm and Benjamini-Hochberg adjustments for a family of p-values.

Pure numpy. Adjusted p-values match R's ``p.adjust`` for ``holm`` and ``BH``
(the Benjamini-Hochberg procedure, called ``fdr_bh`` here). A hypothesis is
rejected when its adjusted p-value is at most ``alpha``.
"""
from __future__ import annotations

from typing import NamedTuple

import numpy as np

METHODS = ("holm", "fdr_bh")


class Adjustment(NamedTuple):
    adjusted: np.ndarray
    reject: np.ndarray


def adjust(pvals, method: str = "holm", alpha: float = 0.05) -> Adjustment:
    """Return adjusted p-values and reject flags in the input order.

    ``method`` is ``"holm"`` or ``"fdr_bh"``. ``alpha`` is the family level
    used only for the reject flags.
    """
    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}")
    if isinstance(alpha, bool) or not isinstance(alpha, (int, float)):
        raise TypeError("alpha must be a real number in [0, 1]")
    alpha = float(alpha)
    if not 0.0 <= alpha <= 1.0:
        raise ValueError("alpha must be between 0 and 1")

    try:
        values = np.asarray(pvals, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise ValueError("pvals must be numeric") from exc
    if values.ndim != 1:
        raise ValueError("pvals must be a one-dimensional sequence")
    if values.size and not np.isfinite(values).all():
        raise ValueError("pvals must be finite")
    if values.size and np.any((values < 0.0) | (values > 1.0)):
        raise ValueError("pvals must lie in [0, 1]")

    if values.size == 0:
        return Adjustment(values.copy(), np.zeros(0, dtype=bool))

    adjusted = _holm(values) if method == "holm" else _fdr_bh(values)
    return Adjustment(adjusted, adjusted <= alpha)


def _holm(p: np.ndarray) -> np.ndarray:
    """Holm (1979) adjusted p-values, R ``p.adjust(..., "holm")``."""
    n = p.size
    order = np.argsort(p, kind="mergesort")
    ranked = p[order]
    multipliers = np.arange(n, 0, -1, dtype=np.float64)
    raw = ranked * multipliers
    adjusted_ranked = np.minimum(1.0, np.maximum.accumulate(raw))
    out = np.empty(n, dtype=np.float64)
    out[order] = adjusted_ranked
    return out


def _fdr_bh(p: np.ndarray) -> np.ndarray:
    """Benjamini-Hochberg (1995) adjusted p-values, R ``p.adjust(..., "BH")``."""
    n = p.size
    order = np.argsort(p, kind="mergesort")
    ranked = p[order]
    ranks = np.arange(1, n + 1, dtype=np.float64)
    raw = ranked * (n / ranks)
    # Enforce monotonicity from the largest p-value back toward the smallest.
    adjusted_ranked = np.minimum(1.0, np.minimum.accumulate(raw[::-1])[::-1])
    out = np.empty(n, dtype=np.float64)
    out[order] = adjusted_ranked
    return out
