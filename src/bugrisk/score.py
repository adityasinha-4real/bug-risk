"""Score one PR with the frozen configuration, through the same feature code as training."""
from __future__ import annotations

import json
import time as clock
from collections.abc import Callable
from dataclasses import asdict, dataclass
from math import isnan
from pathlib import Path

import numpy as np
import pandas as pd

from .evaluate import labels
from .features import build, in_population
from .gitio import EMPTY_TREE, first_parent_history, git
from .history import Change, load_changes, pr_change
from .mining import DEV_REPOS, LINK_COLUMNS
from .models import HORIZON_DAYS, Model, RepoData, load_repo, pool, rank_normalise, tuned
from .szz import run_szz

ROOT = Path(__file__).resolve().parents[2]
# Below this a percentile would be noise. 20 is the positives rule that SPEC.md uses to admit a repo.
MIN_CHANGES, MIN_POSITIVES = 200, 20
RECENT = 500  # the percentile is relative to this many latest landed changes


class TooLittleHistory(Exception):
    pass


@dataclass
class Profile:
    """What is needed to score PRs of one repo: the fitted model and the repo's own scale."""
    model: Model
    pooled: bool
    train: pd.DataFrame
    recent_scores: np.ndarray


@dataclass(frozen=True)
class Score:
    head: str
    percentile: int  # share of the repo's recent landed changes that score lower
    compared_with: int
    reasons: list[str]


def frozen_config() -> dict:
    return json.loads((ROOT / "config" / "final.json").read_text(encoding="utf-8"))


def dev_pool() -> list[RepoData]:
    return [load_repo(ROOT / "data" / r) for r in DEV_REPOS]


def landed_as_pr(repo: str, c: Change) -> tuple[str, str]:
    """(base, head) of the PR that a landed change was: the merged branch, or the squashed commit itself."""
    parents = git(repo, "rev-parse", f"{c.sha}^@").split() if c.parent != EMPTY_TREE else []
    return c.parent, parents[1] if len(parents) > 1 else c.sha


def pr_features(repo: str, base: str, head: str, now: int | None = None) -> pd.Series | None:
    """None if the PR touches no production Python: such changes are outside the population."""
    pr = pr_change(repo, base, head, now)
    if not in_population(pr):
        return None
    return build(repo, [*load_changes(repo, base), pr], only={pr.sha}).set_index("sha").iloc[0]


def build_profile(repo: str, base: str, others: list[RepoData]) -> Profile:
    """Mine the history of `base` and fit the frozen configuration on it. Minutes on a large repo, so cache it."""
    history = load_changes(repo, base)
    features = build(repo, history)
    if len(features) < MIN_CHANGES:
        raise TooLittleHistory(f"{len(features)} production changes have landed, {MIN_CHANGES} are needed")
    szz = run_szz(repo, first_parent_history(repo, base), frozen_config()["labels"])
    links = pd.DataFrame([asdict(x) for x in szz.links], columns=LINK_COLUMNS)
    train = features.assign(time=features.sha.map({c.sha: c.time for c in history}))
    train = train.sort_values("time", kind="stable").reset_index(drop=True)
    return fit_profile(train, links, others, max(c.time for c in history))


def fit_profile(train: pd.DataFrame, links: pd.DataFrame, others: list[RepoData], now: int) -> Profile:
    """Fit the frozen configuration on `train` (oldest first), with labels as known at `now`."""
    cfg = frozen_config()
    y = labels(train, links, now, HORIZON_DAYS)
    if y.sum() < MIN_POSITIVES:
        raise TooLittleHistory(f"{y.sum()} past changes are linked to a later fix, {MIN_POSITIVES} are needed")
    pooled = cfg["scope"] == "pooled"
    X, yy = pool(train, y, others, now + 1, cfg["features"]) if pooled else (train, y)
    p = Profile(tuned(cfg["learner"], X, yy, cfg["features"]), pooled, train, np.empty(0))
    p.recent_scores = np.sort(p.model.score(_scale(p, train.tail(RECENT))))
    return p


def _scale(p: Profile, X: pd.DataFrame) -> pd.DataFrame:
    cols = p.model.features
    return rank_normalise(p.train[cols], X[cols]) if p.pooled else X[cols]


def score_pr(repo: str, base: str, head: str, profile: Profile, now: int | None = None) -> Score | None:
    x = pr_features(repo, base, head, int(clock.time()) if now is None else now)
    return None if x is None else score_features(x, head, profile)


def score_features(x: pd.Series, head: str, profile: Profile) -> Score:
    x = x[profile.model.features].astype(float)
    X = _scale(profile, x.to_frame().T)
    below = np.searchsorted(profile.recent_scores, profile.model.score(X)[0], "left")
    n = len(profile.recent_scores)
    return Score(head, int(100 * below / n), n, reasons(x, profile.model.contributions(X).iloc[0]))


def _n(x: float, one: str, many: str | None = None) -> str:
    return f"{x:.0f} {one if round(x) == 1 else many or one + 's'}"


def _author(x: pd.Series) -> str:
    if not x.author_changes:
        return "the author's first change in this repo"
    return (f"the author has landed {_n(x.author_changes, 'change')} here, "
            f"{x.author_file_changes:.0f} of them in these files")


def _complexity(x: pd.Series) -> str:
    if isnan(x.complexity_before) or isnan(x.complexity_delta):
        return "a touched file could not be parsed, so its complexity is unknown"
    return (f"cyclomatic complexity of the touched files is {x.complexity_before:.0f}, "
            f"changed by {x.complexity_delta:+.0f}")


# Features that say the same thing share one reason. Wording states facts, not causes.
TOPICS: list[tuple[list[str], Callable[[pd.Series], str]]] = [
    (["added", "deleted", "files"],
     lambda x: f"{_n(x.added + x.deleted, 'changed line')} in {_n(x.files, 'production file')}"),
    (["dirs", "entropy"], lambda x: f"the change is spread over {_n(x.dirs, 'directory', 'directories')}"),
    (["author_changes", "author_file_changes", "author_days_since_last"], _author),
    (["file_changes_max", "file_changes_mean"],
     lambda x: f"a touched file has changed {_n(x.file_changes_max, 'time')} before"),
    (["file_authors_max", "file_authors_mean"],
     lambda x: f"a touched file has had {_n(x.file_authors_max, 'author')}"),
    (["file_fixes_max", "file_fixes_mean"],
     lambda x: f"a touched file has had {_n(x.file_fixes_max, 'earlier fix', 'earlier fixes')}"),
    (["file_age_days_mean"], lambda x: f"the touched files are {x.file_age_days_mean:.0f} days old on average"),
    (["missing_coupled"],
     lambda x: f"{_n(x.missing_coupled, 'file')} that usually change with these are not in this PR"),
    (["complexity_before", "complexity_delta"], _complexity),
]


def reasons(x: pd.Series, contributions: pd.Series, top: int = 3) -> list[str]:
    """The topics that raise this score the most. Topics that lower it are not listed."""
    ranked = sorted(((contributions[cols].sum(), text) for cols, text in TOPICS), key=lambda t: -t[0])
    return [text(x) for weight, text in ranked[:top] if weight > 0]
