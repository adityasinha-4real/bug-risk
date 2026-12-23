"""Write changes.csv, links.csv and stats.json for one SZZ variant. stats.json is written last: it marks 'finished'."""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pandas as pd

from .gitio import git, is_prod_code
from .szz import SZZResult, is_branch_merge

# Holdout repos are deliberately not listed: they are a human step in Phase 4.
DEV_REPOS = {"scrapy": "scrapy/scrapy", "pytest": "pytest-dev/pytest",
             "celery": "celery/celery", "sphinx": "sphinx-doc/sphinx"}
LINK_COLUMNS = ["fix_sha", "fix_time", "inducing_sha", "path", "n_lines"]


def change_table(repo: str, history, ref: str = "HEAD") -> pd.DataFrame:
    """One row per landed change that touches production code. Docs/test-only changes are dropped:
    keeping them would inflate every metric with trivially safe rows. Branch merges are dropped too: not PRs."""
    # One git process for the whole history: spawning one per commit is painful on Windows.
    raw = git(repo, "log", "--first-parent", "-m", "--numstat", "--no-renames", "--format=%x1e%H", ref, "--", "*.py")
    sizes = {}
    for rec in raw.split("\x1e")[1:]:
        sha, *lines = rec.strip().split("\n")
        added = deleted = files = 0
        for line in filter(None, lines):
            a, d, path = line.split("\t", 2)
            if a != "-" and is_prod_code(path):
                added, deleted, files = added + int(a), deleted + int(d), files + 1
        if files:
            sizes[sha] = dict(added=added, deleted=deleted, files=files)
    rows = [dict(sha=c.sha, time=c.time, author=c.author, **sizes[c.sha]) for c in history
            if c.sha in sizes and not is_branch_merge(c.message)]
    return pd.DataFrame(rows)


def write_mined(out: Path, changes: pd.DataFrame, res: SZZResult, history) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    links = pd.DataFrame([asdict(x) for x in res.links], columns=LINK_COLUMNS)
    changes.to_csv(out / "changes.csv", index=False)
    links.to_csv(out / "links.csv", index=False)
    stats = dict(head=history[-1].sha, landed=len(history), code_changes=len(changes),
                 inducing=int(links.inducing_sha.nunique()), **asdict(res.stats))
    (out / "stats.json").write_text(json.dumps(stats, indent=1) + "\n", encoding="utf-8")
    return stats


def load_mined(d: str | Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    return pd.read_csv(Path(d) / "changes.csv"), pd.read_csv(Path(d) / "links.csv")
