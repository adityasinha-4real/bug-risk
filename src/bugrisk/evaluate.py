"""FROZEN evaluation harness. The coding loop must not edit this file (scripts/check_frozen.py).

Rules it enforces
1. Time split only. Train on changes that landed before T, test on changes that landed after T.
2. Training labels are what was KNOWN at T: a bug whose fix landed after T is a 0 in training.
3. Test changes need `maturity_days` of later history, so "no bug found yet" means something.
4. precision@k uses expected precision under ties, so a constant scorer gets exactly the base rate.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass

import numpy as np
import pandas as pd

DAY = 86_400


@dataclass
class Fold:
    cutoff: int
    train: pd.DataFrame
    y_train: np.ndarray
    test: pd.DataFrame
    y_test: np.ndarray


def labels(changes: pd.DataFrame, links: pd.DataFrame, known_by: int | None = None,
           within_days: int | None = None) -> np.ndarray:
    """1 if a later fix was traced to the change (fix landed by `known_by`, and within `within_days`)."""
    lk = links if known_by is None else links[links.fix_time <= known_by]
    first_fix = changes.sha.map(lk.groupby("inducing_sha").fix_time.min())
    y = first_fix.notna()
    if within_days is not None:
        y &= (first_fix - changes.time) <= within_days * DAY
    return y.to_numpy(dtype=int)


def folds(changes: pd.DataFrame, links: pd.DataFrame, n_folds: int = 4, test_frac: float = 0.125,
          maturity_days: int = 365) -> Iterator[Fold]:
    """Expanding-window folds over matured changes. Label horizon = maturity_days for every row."""
    ch = changes.sort_values("time", kind="stable").reset_index(drop=True)
    data_end = int(max(ch.time.max(), links.fix_time.max())) if len(links) else int(ch.time.max())
    ch = ch[ch.time <= data_end - maturity_days * DAY].reset_index(drop=True)
    size = int(len(ch) * test_frac)
    if size < 1:
        raise ValueError("not enough matured changes")
    for i in range(n_folds, 0, -1):
        lo, hi = len(ch) - i * size, len(ch) - (i - 1) * size
        cutoff = int(ch.time.iloc[lo])
        train = ch[ch.time < cutoff]
        test = ch.iloc[lo:hi]
        yield Fold(cutoff, train, labels(train, links, cutoff, maturity_days),
                   test, labels(test, links, None, maturity_days))


def precision_at_k(scores: np.ndarray, y: np.ndarray, k: int) -> float:
    scores, y = np.asarray(scores, float), np.asarray(y, float)
    k = min(k, len(y))
    if k < 1 or np.isnan(scores).any():
        raise ValueError("k < 1 or NaN scores")
    kth = np.sort(scores)[::-1][k - 1]
    above, tied = scores > kth, scores == kth
    return float((y[above].sum() + (k - above.sum()) * y[tied].mean()) / k)


def evaluate(changes: pd.DataFrame, links: pd.DataFrame,
             scorer: Callable[[pd.DataFrame, np.ndarray, pd.DataFrame], np.ndarray],
             top: float = 0.10, **fold_kw) -> pd.DataFrame:
    """scorer(train, y_train, test) -> risk scores. It never receives test labels."""
    rows = []
    for f in folds(changes, links, **fold_kw):
        s = scorer(f.train.copy(), f.y_train.copy(), f.test.copy())
        k = max(1, round(top * len(f.test)))
        base = f.y_test.mean()
        p = precision_at_k(s, f.y_test, k)
        rows.append(dict(cutoff=pd.Timestamp(f.cutoff, unit="s").date(), n_train=len(f.train),
                         n_test=len(f.test), positives=int(f.y_test.sum()), k=k, base_rate=base,
                         precision_at_k=p, lift=p / base if base else np.nan))
    return pd.DataFrame(rows)
