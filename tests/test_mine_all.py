import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest
from test_szz import Repo

from bugrisk.gitio import first_parent_history
from bugrisk.szz import latest_only, run_szz

spec = importlib.util.spec_from_file_location("mine_all", Path(__file__).parents[1] / "scripts" / "mine_all.py")
mine_all = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mine_all)


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "r").mkdir()
    r = Repo(tmp_path / "r")
    r.commit("one", app="A = 1\n")
    r.commit("two", app="A = 1\nB = 2\n", lib="C = 1\n")
    r.commit("Fix both", app="A = 10\nB = 20\n")
    r.commit("Fix C", lib="C = 2\n")
    return r


def test_r_links_derived_from_ag_equal_a_direct_r_run(repo):
    h = first_parent_history(str(repo.path))
    ag, r = run_szz(str(repo.path), h, "ag"), run_szz(str(repo.path), h, "r")
    derived = latest_only(ag, h)
    assert len(ag.links) == 3
    assert derived.links == r.links and derived.stats == r.stats


def test_mines_both_variants_and_skips_finished(repo, tmp_path):
    out = tmp_path / "data"
    assert mine_all.mine_repo(repo.path, out) is True
    for v in ("ag", "r"):
        assert {p.name for p in (out / v).iterdir()} == {"changes.csv", "links.csv", "stats.json"}
        assert json.loads((out / v / "stats.json").read_text())["fixes"] == 2
    assert len(pd.read_csv(out / "ag" / "links.csv")) == 3
    assert len(pd.read_csv(out / "r" / "links.csv")) == 2
    assert mine_all.mine_repo(repo.path, out) is False  # finished: untouched


def test_only_dev_repos_are_listed():
    assert set(mine_all.DEV_REPOS) == {"scrapy", "pytest", "celery", "sphinx"}
