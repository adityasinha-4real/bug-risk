import numpy as np
import pandas as pd
import pytest

from bugrisk import models
from bugrisk.analysis import paired_bootstrap, within_churn_quartiles
from bugrisk.evaluate import DAY, evaluate
from bugrisk.models import FEATURES, Model, RepoData, churn_scorer, pooled_scorer, rank_normalise, repo_scorer


def repo_data(n=600, seed=0, start=0):
    """Risk really depends on file_fixes_mean, so a working model must find it."""
    rng = np.random.default_rng(seed)
    x = pd.DataFrame(rng.exponential(5, (n, len(FEATURES))), columns=FEATURES)
    x.loc[rng.random(n) < 0.1, "complexity_before"] = np.nan
    x.insert(0, "sha", [f"{seed}-{i}" for i in range(n)])
    x.insert(1, "time", start + np.arange(n) * 5 * DAY)
    bad = x[rng.random(n) < np.clip(x.file_fixes_mean / 30, 0, 0.9)]
    links = pd.DataFrame(dict(inducing_sha=bad.sha, fix_time=bad.time + rng.integers(1, 300, len(bad)) * DAY))
    return RepoData(x, links)


def test_rank_normalise_uses_the_reference_not_the_batch():
    ref = pd.DataFrame(dict(a=[1.0, 2, 2, 4, np.nan]))
    got = rank_normalise(ref, pd.DataFrame(dict(a=[0.0, 2, 3, 9, np.nan])))
    assert got.a.tolist()[:4] == [0, 0.5, 0.75, 1] and np.isnan(got.a.iloc[4])


@pytest.mark.parametrize("learner", ["logistic", "xgboost"])
def test_model_finds_signal_and_contributions_add_up(learner):
    d = repo_data()
    y = d.changes.sha.isin(d.links.inducing_sha).to_numpy(int)
    m = Model(learner, models.GRIDS[learner][0], FEATURES).fit(d.changes, y)
    s, parts = m.score(d.changes), m.contributions(d.changes)
    assert np.isfinite(s).all() and list(parts.columns) == FEATURES
    assert np.corrcoef(s, d.changes.file_fixes_mean)[0, 1] > 0.4
    # contributions explain the score up to a constant
    assert np.ptp(parts.sum(axis=1).to_numpy() - s) < 1e-3
    assert parts.abs().mean().idxmax() == "file_fixes_mean"


def test_tuning_validates_on_later_rows_only(monkeypatch):
    d, seen = repo_data(), []
    real = Model.fit

    def spy(self, X, y):
        seen.append((X.time.min(), X.time.max(), len(X)))
        return real(self, X, y)
    monkeypatch.setattr(Model, "fit", spy)
    y = d.changes.sha.isin(d.links.inducing_sha).to_numpy(int)
    models.tuned("logistic", d.changes, y, FEATURES)
    *inner, final = seen
    cut = d.changes.time.iloc[450]
    assert len(inner) == len(models.GRIDS["logistic"]) and all(hi < cut for _, hi, _ in inner)
    assert final[2] == len(d.changes)


def test_pooled_scorer_sees_nothing_after_the_cutoff(monkeypatch):
    a, b = repo_data(seed=0), repo_data(seed=1, start=3 * DAY)
    seen = []

    def fake(learner, X, y, features):
        seen.append((X, y))
        return Model(learner, models.GRIDS[learner][0], features).fit(X, y)
    monkeypatch.setattr(models, "tuned", fake)
    cutoffs = [pd.Timestamp(c).timestamp() for c in
               evaluate(a.changes, a.links, pooled_scorer("logistic", [b])).cutoff]
    known = pd.concat([a.links, b.links]).set_index("inducing_sha").fix_time
    for (X, y), cut in zip(seen, cutoffs, strict=True):
        assert X.time.max() < cut + DAY and X.time.is_monotonic_increasing
        assert {s[0] for s in X.sha} == {"0", "1"}
        assert (known[X.sha[y == 1]] < cut + DAY).all()
        assert X[FEATURES].max().max() <= 1  # ranks


def test_scorers_run_through_the_frozen_harness():
    d = repo_data()
    for s in (churn_scorer, repo_scorer("logistic"), repo_scorer("xgboost")):
        t = evaluate(d.changes, d.links, s)
        assert len(t) == 4 and t.precision_at_k.between(0, 1).all()


def test_paired_bootstrap():
    rng = np.random.default_rng(0)
    y = [(rng.random(200) < 0.2).astype(int) for _ in range(4)]
    noise = [rng.random(200) for _ in y]
    same = paired_bootstrap(y, noise, noise, reps=200)
    assert (same["diff"], same["low"], same["high"]) == (0, 0, 0)
    good = paired_bootstrap(y, [v + n / 10 for v, n in zip(y, noise, strict=True)], noise, reps=200)
    assert good["low"] > 0.5 and good["low"] <= good["diff"] <= good["high"]
    assert good == paired_bootstrap(y, [v + n / 10 for v, n in zip(y, noise, strict=True)], noise, reps=200)


def test_quartiles_hold_size_fixed():
    churn = np.arange(80.0)
    y = np.zeros(80, int)
    y[[0, 20, 40, 60]] = 1  # the smallest change of every quartile
    t = within_churn_quartiles([y], [churn], dict(churn=[churn], oracle=[y.astype(float)]))
    assert t.quartile.tolist() == [1, 2, 3, 4] and (t.base_rate == 0.05).all()
    assert (t.churn == 0).all() and (t.oracle == 0.5).all()  # k = 2 of 20
