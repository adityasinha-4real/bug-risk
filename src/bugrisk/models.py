"""Scorers for evaluate(). Grids, seed and preprocessing were fixed before the first result was seen."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from xgboost import DMatrix, XGBClassifier

from .evaluate import labels
from .features import GROUPS

FEATURES = [c for g in GROUPS.values() for c in g.columns]
HORIZON_DAYS = 365
SEED = 0
MIN_POSITIVES = 5
# The first entry is the default when the inner window has too few positives to tune on.
GRIDS = {
    "logistic": [dict(C=0.1), dict(C=0.01), dict(C=1.0)],
    "xgboost": [dict(max_depth=d, n_estimators=n) for d in (2, 4) for n in (100, 300)],
}
Scorer = Callable[[pd.DataFrame, np.ndarray, pd.DataFrame], np.ndarray]


@dataclass
class RepoData:
    changes: pd.DataFrame  # sha, time and every feature
    links: pd.DataFrame


def load_repo(data: str | Path, variant: str = "r") -> RepoData:
    d = Path(data)
    changes = pd.read_csv(d / variant / "changes.csv", usecols=["sha", "time"])
    features = pd.read_csv(d / "features.csv")
    merged = changes.merge(features, on="sha", validate="one_to_one")
    if len(merged) != len(changes):
        raise ValueError(f"{d}: features.csv is stale, run scripts/build_features.py")
    return RepoData(merged, pd.read_csv(d / variant / "links.csv"))


class Model:
    """score() is in log-odds. contributions() splits it by feature, up to a constant."""

    def __init__(self, learner: str, params: dict, features: list[str]):
        self.learner, self.params, self.features = learner, params, list(features)

    def _dense(self, X: pd.DataFrame) -> np.ndarray:
        """Signed log1p tames heavy tails, then standardise. NaN becomes the mean (0) plus an indicator."""
        raw = X[self.features].to_numpy(float)
        z = np.sign(raw) * np.log1p(np.abs(raw))
        if not hasattr(self, "mean"):
            self.mean = np.nan_to_num(np.nanmean(z, axis=0))
            sd = np.nan_to_num(np.nanstd(z, axis=0))
            self.sd = np.where(sd > 0, sd, 1.0)
        z = (z - self.mean) / self.sd
        return np.hstack([np.nan_to_num(z, nan=0.0), np.isnan(z).astype(float)])

    # One thread: with subsampling, xgboost's result depends on the thread count even under a fixed seed.
    def fit(self, X: pd.DataFrame, y: np.ndarray) -> Model:
        if self.learner == "logistic":
            self.est = LogisticRegression(max_iter=2000, **self.params).fit(self._dense(X), y)
        else:
            self.est = XGBClassifier(learning_rate=0.05, subsample=0.8, colsample_bytree=0.8, min_child_weight=5,
                                     random_state=SEED, n_jobs=1, **self.params)
            self.est.fit(X[self.features].astype(float), y)
        return self

    def score(self, X: pd.DataFrame) -> np.ndarray:
        if self.learner == "logistic":
            return self.est.decision_function(self._dense(X))
        return self.est.predict(X[self.features].astype(float), output_margin=True).astype(float)

    def contributions(self, X: pd.DataFrame) -> pd.DataFrame:
        if self.learner == "logistic":
            parts = self._dense(X) * self.est.coef_[0]
            n = len(self.features)
            parts = parts[:, :n] + parts[:, n:]
        else:
            m = DMatrix(X[self.features].astype(float))
            parts = self.est.get_booster().predict(m, pred_contribs=True)[:, :-1]
        return pd.DataFrame(parts, columns=self.features, index=X.index)


def tuned(learner: str, X: pd.DataFrame, y: np.ndarray, features: list[str]) -> Model:
    """Pick from the grid on the last quarter of the training window (by time), then refit on all of it."""
    cut = int(len(X) * 0.75)
    grid = GRIDS[learner]
    best = grid[0]
    if min(y[:cut].sum(), y[cut:].sum()) >= MIN_POSITIVES:
        ap = [average_precision_score(y[cut:], Model(learner, p, features).fit(X.iloc[:cut], y[:cut])
                                      .score(X.iloc[cut:])) for p in grid]
        best = grid[int(np.argmax(ap))]
    return Model(learner, best, features).fit(X, y)


def rank_normalise(ref: pd.DataFrame, X: pd.DataFrame) -> pd.DataFrame:
    """Each value becomes its mid-rank share within `ref`, so one PR can be normalised on its own. NaN stays NaN."""
    out = {}
    for col in X.columns:
        known = np.sort(ref[col].dropna().to_numpy(float))
        x = X[col].to_numpy(float)
        mid = (np.searchsorted(known, x, "left") + np.searchsorted(known, x, "right")) / 2
        out[col] = np.where(np.isnan(x) | (len(known) == 0), np.nan, mid / max(len(known), 1))
    return pd.DataFrame(out, index=X.index)


def churn_scorer(train, y, test) -> np.ndarray:
    return (test.added + test.deleted).to_numpy(float)


def repo_scorer(learner: str, features: list[str] = FEATURES) -> Scorer:
    return lambda train, y, test: tuned(learner, train, y, features).score(test)


def pool(train: pd.DataFrame, y: np.ndarray, others: list[RepoData], cutoff: int,
         features: list[str]) -> tuple[pd.DataFrame, np.ndarray]:
    """Rank-normalised training rows of this repo and of `others`, with labels as known at the cutoff."""
    parts, ys = [], []
    for rows, lab in [(train, y)] + [(o.changes[o.changes.time < cutoff], None) for o in others]:
        lab = labels(rows, others[len(parts) - 1].links, cutoff, HORIZON_DAYS) if lab is None else lab
        if len(rows):
            ranked = rank_normalise(rows[features], rows[features])
            parts.append(pd.concat([rows[["sha", "time"]], ranked], axis=1))
        else:
            parts.append(rows[["sha", "time"]])
        ys.append(lab)
    X, y = pd.concat(parts, ignore_index=True), np.concatenate(ys)
    order = np.argsort(X.time.to_numpy(), kind="stable")
    return X.iloc[order].reset_index(drop=True), y[order]


def pooled_scorer(learner: str, others: list[RepoData], features: list[str] = FEATURES) -> Scorer:
    def scorer(train, y, test):
        X, yy = pool(train, y, others, int(test.time.min()), features)  # the fold cutoff is the first test change
        return tuned(learner, X, yy, features).score(rank_normalise(train[features], test[features]))
    return scorer
