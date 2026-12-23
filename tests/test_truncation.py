import pandas as pd
import pytest
from fastrepo import FastRepo, lines

from bugrisk.gitio import first_parent_history
from bugrisk.mining import change_table
from bugrisk.truncation import leaks


@pytest.fixture
def repo(tmp_path):
    r = FastRepo(tmp_path / "r.git")
    for i in range(1, 7):
        r.add(f"change {i}", {"a.py": lines(i * 3)})
    return r.build()


def churn(repo):
    t = change_table(repo, first_parent_history(repo))
    return pd.DataFrame(dict(sha=t.sha, churn=t.added + t.deleted))


def leaky(repo):
    """Counts landed changes in the whole repo, including the ones after c."""
    t = churn(repo)
    return t.assign(total=len(t))


def test_churn_has_no_leak(repo, tmp_path):
    assert leaks(str(repo.path), churn, [repo.sha[2], repo.sha[4]], tmp_path / "cuts") == []


def test_leaky_feature_is_caught(repo, tmp_path):
    found = leaks(str(repo.path), leaky, [repo.sha[2], repo.sha[4]], tmp_path / "cuts")
    assert [(x.sha, x.column, x.full, x.cut) for x in found] == [
        (repo.sha[2], "total", 6, 2), (repo.sha[4], "total", 6, 4)]


def test_nan_equals_nan_but_not_a_number(repo, tmp_path):
    def nan_until_later(r):
        t = churn(r)
        return t.assign(both_nan=float("nan"), late=1.0 if len(t) > 3 else float("nan"))
    found = leaks(str(repo.path), nan_until_later, [repo.sha[2]], tmp_path / "cuts")
    assert [x.column for x in found] == ["late"]
