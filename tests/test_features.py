import functools
import math

import pytest
from fastrepo import FastRepo, lines

from bugrisk.complexity import cyclomatic
from bugrisk.features import GROUPS, build
from bugrisk.truncation import leaks


@functools.lru_cache
def table(path):
    return build(path).set_index("sha")


def row(repo, mark):
    return table(str(repo.path)).loc[repo.sha[mark]]


def test_size_and_diffusion(tmp_path):
    r = FastRepo(tmp_path / "r")
    r.add("init", {"pkg/a.py": lines(4), "pkg/sub/b.py": lines(1), "tests/test_a.py": lines(9)})
    # a: +2 -1, b: +1 -0, new top-level file: +4. Test file ignored. Shares 3/8, 1/8, 4/8.
    c = r.add("edit", {"pkg/a.py": lines(3) + "y = 1\nz = 2\n", "pkg/sub/b.py": lines(2), "top.py": lines(4),
                       "tests/test_a.py": lines(1)})
    x = row(r.build(), c)
    assert (x.added, x.deleted, x.files, x.dirs) == (7, 1, 3, 3)
    assert x.entropy == pytest.approx(3 / 8 * math.log2(8 / 3) + 1 / 8 * 3 + 1 / 2 * 1)


def test_one_file_has_zero_entropy(tmp_path):
    r = FastRepo(tmp_path / "r")
    c = r.add("init", {"a.py": lines(4)})
    assert row(r.build(), c).entropy == 0


ANN, BOB, BOBBY = "Ann <ann@x.org>", "Bob <bob@x.org>", "Bobby <bobby@home.org>"


def test_author(tmp_path):
    r = FastRepo(tmp_path / "r")
    first = r.add("init", {"a.py": lines(1), "b.py": lines(1)}, ANN)
    r.add("bob a", {"a.py": lines(2)}, BOB, days=2)
    r.add("bob b", {"b.py": lines(2)}, BOB, days=3)
    c = r.add("bob a+b", {"a.py": lines(3), "b.py": lines(3), "new.py": lines(1)}, BOB, days=4)
    d = r.add("ann b", {"b.py": lines(4)}, ANN, days=5)
    r.build()
    x = row(r, first)
    assert (x.author_changes, x.author_file_changes) == (0, 0) and math.isnan(x.author_days_since_last)
    x = row(r, c)
    assert (x.author_changes, x.author_file_changes, x.author_days_since_last) == (2, 2, 4)
    x = row(r, d)
    assert (x.author_changes, x.author_file_changes, x.author_days_since_last) == (1, 1, 14)


def test_mailmap_counts_only_once_it_has_landed(tmp_path):
    r = FastRepo(tmp_path / "r")
    r.add("one", {"a.py": lines(1)}, BOBBY)
    before = r.add("two", {"a.py": lines(2)}, BOB)
    r.add("map", {".mailmap": "Bob <bob@x.org> <bobby@home.org>\n"}, ANN)
    after = r.add("three", {"a.py": lines(3)}, BOB)
    r.build()
    assert row(r, before).author_changes == 0  # HEAD's mailmap would say 1
    assert row(r, after).author_changes == 2


def test_merged_pr_belongs_to_its_author_not_the_merger(tmp_path):
    r = FastRepo(tmp_path / "r")
    base = r.add("init", {"a.py": lines(1)}, BOB)
    pr = r.add("wip", {"a.py": lines(2)}, BOB, branch="pr", base=base)
    m = r.add("Merge pull request #1 from b/pr\n\nGrow", {"a.py": lines(2)}, ANN, merge=pr)
    assert row(r.build(), m).author_changes == 1


def test_file_history_follows_renames(tmp_path):
    r = FastRepo(tmp_path / "r")
    r.add("init", {"a.py": lines(20), "b.py": lines(5)}, ANN)
    r.add("Fix a", {"a.py": lines(21)}, BOB, days=2)
    r.add("Fix typo in docs", {"a.py": lines(22)}, BOB, days=1)  # not a bug fix
    r.add("move", {"a.py": None, "sub/a.py": lines(22)}, ANN, days=1)
    c = r.add("Fix a again", {"sub/a.py": lines(23), "b.py": lines(6), "new.py": lines(1)}, ANN, days=6)
    r.build()
    x = row(r, c)  # a: 4 changes, 2 authors, 1 fix, 10 days. b: 1, 1, 0, 10. new: 0, 0, 0, 0.
    assert (x.file_changes_max, x.file_changes_mean) == (4, pytest.approx(5 / 3))
    assert (x.file_authors_max, x.file_authors_mean) == (2, 1)
    assert (x.file_fixes_max, x.file_fixes_mean) == (1, pytest.approx(1 / 3))
    assert x.file_age_days_mean == pytest.approx(20 / 3)


def test_coupling(tmp_path):
    r = FastRepo(tmp_path / "r")
    for i in range(1, 6):  # a, b and tests/test_a.py change together 5 times
        r.add(f"both {i}", {"a.py": lines(i), "b.py": lines(i), "tests/test_a.py": lines(i)})
    four = r.add("a, 5 together", {"a.py": lines(9)})
    for i in range(4):
        r.add(f"a alone {i}", {"a.py": lines(20 + i)})
    half = r.add("a, 5 of 10", {"a.py": lines(30)})
    under = r.add("a, 5 of 11", {"a.py": lines(31)})
    whole = r.add("b with a", {"b.py": lines(31), "a.py": lines(32)})
    r.add("drop a", {"a.py": None})
    gone = r.add("b, a is gone", {"b.py": lines(33)})
    r.build()
    assert row(r, four).missing_coupled == 2  # b and the test
    assert row(r, half).missing_coupled == 2  # confidence is exactly 0.5
    assert row(r, under).missing_coupled == 0
    assert row(r, whole).missing_coupled == 1  # only the test is missing
    assert row(r, gone).missing_coupled == 1  # a no longer exists, so it cannot be missing


def test_coupling_needs_support_of_five(tmp_path):
    r = FastRepo(tmp_path / "r")
    for i in range(1, 5):
        r.add(f"both {i}", {"a.py": lines(i), "b.py": lines(i)})
    c = r.add("a", {"a.py": lines(9)})
    assert row(r.build(), c).missing_coupled == 0


CC = """def f(x):
    if x and x > 1 or x < 0:
        return [i for i in x if i]
    while x:
        x -= 1
    try:
        pass
    except ValueError:
        pass
    return 1 if x else 2
"""


def test_cyclomatic_by_hand():
    # f 1, if 1, and 1, or 1, for-in 1, its if 1, while 1, except 1, ternary 1
    assert cyclomatic(CC) == 9
    assert cyclomatic("x = 1\n") == 0
    assert math.isnan(cyclomatic("print 'python 2'\n"))


def test_complexity(tmp_path):
    r = FastRepo(tmp_path / "r")
    first = r.add("init", {"a.py": CC, "b.py": "def g():\n    pass\n"})
    c = r.add("edit", {"a.py": CC + "if f:\n    pass\n", "b.py": None})
    bad = r.add("break", {"a.py": "def (\n"})
    fixed = r.add("repair", {"a.py": CC})
    r.build()
    assert (row(r, first).complexity_before, row(r, first).complexity_delta) == (0, 10)
    assert (row(r, c).complexity_before, row(r, c).complexity_delta) == (10, 0)  # +1 if, -1 g
    assert row(r, bad).complexity_before == 10 and math.isnan(row(r, bad).complexity_delta)
    assert math.isnan(row(r, fixed).complexity_before) and math.isnan(row(r, fixed).complexity_delta)


# ---- P2.1 for every group ----

@pytest.fixture(scope="module")
def busy(tmp_path_factory):
    """Several authors, a rename, a merge, tests, fixes, coupling, a syntax error and a late .mailmap."""
    r = FastRepo(tmp_path_factory.mktemp("busy") / "r")
    ann, bob, bob2 = ANN, BOB, BOBBY
    marks = [r.add("init", {"p/a.py": lines(5), "p/b.py": lines(5), "tests/test_a.py": lines(2)}, ann)]
    for i in range(6):
        marks.append(r.add(f"Fix a {i}" if i % 2 else f"grow {i}",
                           {"p/a.py": lines(6 + i), "p/b.py": lines(6 + i), "tests/test_a.py": lines(3 + i)},
                           [ann, bob, bob2][i % 3], days=3))
    marks.append(r.add("alone", {"p/a.py": lines(3) + "if x0:\n    pass\n"}, bob2))
    marks.append(r.add("move", {"p/a.py": None, "p/c.py": lines(3) + "if x0:\n    pass\n"}, ann))
    pr = r.add("wip", {"p/b.py": "def broken(:\n"}, bob, branch="pr", base=marks[-1])
    marks.append(r.add("Merge pull request #1 from b/pr\n\nBreak b", {"p/b.py": "def broken(:\n"}, ann, merge=pr))
    r.add("map", {".mailmap": "Bob <bob@x.org> <bobby@home.org>\n"}, ann)
    marks.append(r.add("Fix c", {"p/c.py": lines(4)}, bob2))
    marks.append(r.add("later", {"p/c.py": lines(9), "p/b.py": lines(2)}, bob))
    r.build()
    r.marks = marks
    return r


def test_truncation_holds_for_every_group(busy, tmp_path):
    full = build(str(busy.path))
    assert list(full.columns) == ["sha", *(k for g in GROUPS.values() for k in g.columns)]
    shas = [busy.sha[m] for m in busy.marks[4:-1]]
    assert leaks(str(busy.path), build, shas, tmp_path / "cuts") == []
