from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import pytest
from fastrepo import FastRepo, lines

from bugrisk.features import build
from bugrisk.history import load_changes
from bugrisk.models import FEATURES, RepoData
from bugrisk.score import TooLittleHistory, build_profile, landed_as_pr, pr_features, reasons, score_pr


def history(path, n=260, fix_every=8):
    """A repo where every 8th change fixes a line that an earlier change wrote."""
    r = FastRepo(path)
    for i in range(n):
        body = lines(10) + f"v = {i}\n" + lines(i % 7, "z")
        r.add(f"Fix v {i}" if i % fix_every == fix_every - 1 else f"edit {i}", {f"p/m{i % 5}.py": body}, days=2)
    base = r.tip["main"]
    r.pr = r.add("wip", {"p/m0.py": lines(40, "q"), "p/new.py": lines(5)}, "Bob <b@x.org>", branch="pr", base=base)
    r.docs = r.add("docs", {"README.md": "hi\n"}, branch="docs", base=base)
    r.merge = r.add("Merge pull request #1 from b/pr\n\nGrow", {"p/m0.py": lines(40, "q"), "p/new.py": lines(5)},
                    merge=r.pr)
    r.base = base
    return r.build()


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    return history(tmp_path_factory.mktemp("s") / "r")


def other(seed=0, n=300):
    rng = np.random.default_rng(seed)
    x = pd.DataFrame(rng.exponential(5, (n, len(FEATURES))), columns=FEATURES)
    x.insert(0, "sha", [f"o{i}" for i in range(n)])
    x.insert(1, "time", 1_590_000_000 + np.arange(n) * 86_400)
    bad = x[x.added > 9]
    return RepoData(x, pd.DataFrame(dict(inducing_sha=bad.sha, fix_time=bad.time + 86_400)))


def test_replayed_changes_have_identical_features(repo):
    path = str(repo.path)
    landed = build(path).set_index("sha")
    changes = [c for c in load_changes(path) if c.sha in landed.index]
    replay = [changes[-1], *changes[100:110]]  # the first one is a real merge
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda c: pr_features(path, *landed_as_pr(path, c), now=c.time), replay))
    for c, x in zip(replay, got, strict=True):
        pd.testing.assert_series_equal(x, landed.loc[c.sha], check_names=False)
    assert landed_as_pr(path, changes[-1])[1] == repo.sha[repo.pr] != changes[-1].sha


def test_score_pr(repo):
    path, base = str(repo.path), repo.sha[repo.base]
    profile = build_profile(path, base, [other()])
    s = score_pr(path, base, repo.sha[repo.pr], profile)
    assert 0 <= s.percentile <= 100 and len(s.reasons) <= 3 and all(isinstance(x, str) for x in s.reasons)
    assert s.head == repo.sha[repo.pr]
    assert score_pr(path, base, repo.sha[repo.docs], profile) is None  # no production Python


def test_too_little_history(tmp_path):
    r = history(tmp_path / "small", n=30)
    with pytest.raises(TooLittleHistory, match="30 production changes"):
        build_profile(str(r.path), r.sha[r.base], [other()])


def test_reasons_merge_related_features_and_drop_negative_ones():
    x = pd.Series(0.0, index=FEATURES)
    x[["added", "deleted", "files", "file_fixes_max", "missing_coupled"]] = [120, 30, 4, 7, 2]
    parts = pd.Series(0.0, index=FEATURES)
    parts[["added", "deleted", "file_fixes_max", "missing_coupled", "author_changes"]] = [0.4, 0.3, 0.5, -0.2, 0.1]
    got = reasons(x, parts)
    assert got[0] == "150 changed lines in 4 production files"
    assert got[1].startswith("a touched file has had 7 earlier fixes")
    assert len(got) == 3 and "first" in got[2]
