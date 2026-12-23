"""Uncertainty and size control for a set of folds. Inputs are lists with one array per fold."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .evaluate import precision_at_k

TOP = 0.10


def p_at_top(scores: np.ndarray, y: np.ndarray) -> float:
    return precision_at_k(scores, y, max(1, round(TOP * len(y))))


def paired_bootstrap(ys, model, churn, reps: int = 2000, seed: int = 0) -> dict[str, float]:
    """Model minus churn, mean over folds. Test changes are resampled within each fold, the same ones for both.
    It covers luck in the test sample, not retraining or fold choice."""
    rng = np.random.default_rng(seed)
    diffs = np.zeros(reps)
    for y, m, c in zip(ys, model, churn, strict=True):
        for r in range(reps):
            i = rng.integers(0, len(y), len(y))
            diffs[r] += p_at_top(m[i], y[i]) - p_at_top(c[i], y[i])
    point = float(np.mean([p_at_top(m, y) - p_at_top(c, y) for y, m, c in zip(ys, model, churn, strict=True)]))
    low, high = np.percentile(diffs / len(ys), [2.5, 97.5])
    return dict(diff=point, low=float(low), high=float(high))


def within_churn_quartiles(ys, churns, scores: dict[str, list[np.ndarray]]) -> pd.DataFrame:
    """p@10% among changes of similar size: quartiles of churn within each fold, then the mean over folds."""
    rows = []
    for f, (y, churn) in enumerate(zip(ys, churns, strict=True)):
        q = pd.Series(churn).rank(method="first", pct=True).mul(4).apply(np.ceil).to_numpy(int)
        for k in range(1, 5):
            i = q == k
            rows.append(dict(quartile=k, base_rate=y[i].mean(),
                             **{name: p_at_top(s[f][i], y[i]) for name, s in scores.items()}))
    return pd.DataFrame(rows).groupby("quartile", as_index=False).mean()
