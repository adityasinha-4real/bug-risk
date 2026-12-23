import os
import subprocess

import pytest

from bugrisk.gitio import first_parent_history
from bugrisk.szz import code_lines, is_branch_merge, is_fix, run_szz


class Repo:
    def __init__(self, path):
        self.path, self.t = path, 1_600_000_000
        self.git("init", "-q", "-b", "main")

    def git(self, *a):
        self.t += 60
        env = {**os.environ, "GIT_AUTHOR_DATE": f"{self.t} +0000", "GIT_COMMITTER_DATE": f"{self.t} +0000",
               "GIT_CONFIG_GLOBAL": os.devnull}
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
             "-c", "core.autocrlf=false", *a],
            cwd=self.path, env=env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, msg, **files):
        for name, text in files.items():
            (self.path / f"{name}.py").write_text(text, newline="\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)
        return self.git("rev-parse", "HEAD")

    def szz(self, variant="ag"):
        r = run_szz(str(self.path), first_parent_history(str(self.path)), variant)
        return r, {(x.fix_sha, x.inducing_sha) for x in r.links}


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def test_links_fix_to_introducing_commit(repo):
    repo.commit("init", app="def f(x):\n    return x\n")
    bad = repo.commit("add g", app="def f(x):\n    return x\n\ndef g(x):\n    return x / 0\n")
    fix = repo.commit("Fix crash in g", app="def f(x):\n    return x\n\ndef g(x):\n    return x / 1\n")
    assert repo.szz()[1] == {(fix, bad)}


def test_ignores_reindent_comment_and_docstring(repo):
    a = repo.commit("init", app='def f(x):\n    """Old doc."""\n    # old note\n    return x+1\n')
    repo.commit("reindent", app='def f(x):\n        """Old doc."""\n        # old note\n        return x+1\n')
    fix = repo.commit("Fix f", app='def f(x):\n        """New doc."""\n        # new note\n        return x+2\n')
    r, links = repo.szz()
    assert links == {(fix, a)}  # blame sees through the reindent
    assert sum(x.n_lines for x in r.links) == 1  # only the return line counts


def test_add_only_fix_is_counted_not_linked(repo):
    repo.commit("init", app="def f(x):\n    return x\n")
    repo.commit("Fix None handling", app="def f(x):\n    if x is None:\n        return 0\n    return x\n")
    r, links = repo.szz()
    assert links == set() and r.stats.no_blameable_lines == 1


def test_follows_rename(repo):
    body = "".join(f"def f{i}(x):\n    return x + {i}\n\n" for i in range(8))
    bad = repo.commit("init", old=body)
    repo.git("mv", "old.py", "new.py")
    repo.git("commit", "-q", "-m", "move")
    fix = repo.commit("Fix f3", new=body.replace("x + 3", "x + 33"))
    assert repo.szz()[1] == {(fix, bad)}


def test_merged_pr_is_blamed_on_the_merge(repo):
    repo.commit("init", app="A = 1\n")
    repo.git("checkout", "-q", "-b", "pr")
    inner = repo.commit("wip", app="A = 1\nB = 2\n")
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "--no-ff", "pr", "-m", "Merge pull request #1 from u/pr\n\nAdd B")
    merge = repo.git("rev-parse", "HEAD")
    fix = repo.commit("Fix B", app="A = 1\nB = 3\n")
    links = repo.szz()[1]
    assert links == {(fix, merge)} and inner != merge


def test_r_variant_keeps_latest_candidate(repo):
    a = repo.commit("one", app="A = 1\n")
    b = repo.commit("two", app="A = 1\nB = 2\n")
    fix = repo.commit("Fix both", app="A = 10\nB = 20\n")
    assert repo.szz("ag")[1] == {(fix, a), (fix, b)}
    assert repo.szz("r")[1] == {(fix, b)}


def test_deleted_line_that_looks_like_a_header(repo):
    # A removed line '-- a/x' renders as '--- a/x' in the diff.
    a = repo.commit("init", app='S = """\n-- a/x.py\n"""\nY = 1\n')
    fix = repo.commit("Fix sql", app='S = """\n"""\nY = 2\n')
    r, links = repo.szz()
    assert links == {(fix, a)} and {x.path for x in r.links} == {"app.py"}


@pytest.mark.parametrize("msg,want", [
    ("Fix crash on empty input", True), ("fixes #12: wrong default", True),
    ("Fix typo in docs", False), ("Add prefix option", False), ("Fix flaky tests", False),
    ("Merge pull request #9 from u/x\n\nFix race in pool", True),
    ("Merge pull request #9 from u/fix-x\n\nAdd feature", False),
])
def test_is_fix(msg, want):
    assert is_fix(msg) is want


def test_code_lines_survives_python2():
    assert code_lines("print 'x'\n# c\n\n") == {1}


@pytest.mark.parametrize("msg,want", [
    ("Merge branch 'master' into bigbeat", True), ("Merge remote-tracking branch 'upstream/features'", True),
    ("merge features into master to begin the 2.9 line", True), ("Merge with default", True),
    ("Automated merge with ssh://hg.example.org/x", True),
    ("Merge pull request #9 from u/x\n\nFix race in pool", False),
    ("Merge adjacent hunks in output", False),
    ("Merged in someone/pytest/python-classes-glob (pull request #225)", False),
])
def test_is_branch_merge(msg, want):
    assert is_branch_merge(msg) is want
