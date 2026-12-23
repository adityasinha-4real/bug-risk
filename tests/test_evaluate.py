"""FROZEN with evaluate.py."""
import numpy as np
import pandas as pd
import pytest

from bugrisk.evaluate import DAY, evaluate, folds, labels, precision_at_k


def data(n=1000, seed=0):
    rng = np.random.default_rng(seed)
    ch = pd.DataFrame(dict(sha=[f"c{i}" for i in range(n)], time=np.arange(n) * 5 * DAY, x=rng.random(n)))
    bad = ch[rng.random(n) < 0.2]
    lk = pd.DataFrame(dict(inducing_sha=bad.sha, fix_time=bad.time + rng.integers(1, 600, len(bad)) * DAY))
    return ch, lk[lk.fix_time <= ch.time.max()]


def test_no_future_information_reaches_training():
    ch, lk = data()
    for f in folds(ch, lk):
        assert f.train.time.max() < f.cutoff <= f.test.time.min()
        known = set(lk[lk.fix_time <= f.cutoff].inducing_sha)
        assert set(f.train.sha[f.y_train == 1]) <= known
        # and the rule bites: some truly buggy training rows are still labelled 0
        assert (labels(f.train, lk, None, 365) > f.y_train).any()


def test_test_rows_are_matured():
    ch, lk = data()
    assert max(f.test.time.max() for f in folds(ch, lk)) <= ch.time.max() - 365 * DAY


def test_constant_scorer_gets_base_rate():
    ch, lk = data()
    t = evaluate(ch, lk, lambda tr, y, te: np.zeros(len(te)))
    assert np.allclose(t.precision_at_k, t.base_rate)


def test_precision_at_k():
    y = np.array([1, 0, 1, 0])
    assert precision_at_k(np.array([4, 3, 2, 1]), y, 2) == 0.5
    assert precision_at_k(np.array([4, 1, 3, 2]), y, 2) == 1.0
    assert precision_at_k(np.array([9, 1, 1, 1]), y, 2) == pytest.approx((1 + 1 / 3) / 2)
    with pytest.raises(ValueError):
        precision_at_k(np.array([np.nan, 1, 1, 1]), y, 2)
