"""Label precision from the hand audit. Refuses to report until every verdict is filled in."""
from __future__ import annotations

from math import sqrt
from pathlib import Path

import pandas as pd

YES, NO = {"y", "yes", "1", "true"}, {"n", "no", "0", "false"}
QUESTIONS = ("is_real_fix", "is_inducing")


def wilson(hits: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    p, d = hits / n, 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return centre - half, centre + half


def audit(path: str | Path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    if df.empty:
        raise ValueError("no rows")
    verdicts = df[list(QUESTIONS)].apply(lambda s: s.str.strip().str.lower())
    unusable = ~verdicts.isin(YES | NO).all(axis=1)
    if unusable.any():
        raise ValueError(f"{unusable.sum()} of {len(df)} rows have a blank or unreadable verdict (use y or n)")
    rows = []
    for name, idx in [("all", df.index), *df.groupby("repo").groups.items()]:
        for q in QUESTIONS:
            hits, n = int(verdicts.loc[idx, q].isin(YES).sum()), len(idx)
            lo, hi = wilson(hits, n)
            rows.append(dict(repo=name, question=q, hits=hits, n=n, precision=hits / n, low=lo, high=hi))
    return pd.DataFrame(rows)
