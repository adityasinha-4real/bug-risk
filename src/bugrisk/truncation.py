"""Truncation test: features of change c must be the same when nothing after c exists.

The cut repo is a real clone that holds only c and its ancestors, so a feature cannot reach the future by any route.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .gitio import git


@dataclass(frozen=True)
class Leak:
    sha: str
    column: str
    full: object
    cut: object


def cut_clone(repo: str, sha: str, dest: Path) -> str:
    dest.mkdir(parents=True)
    git(str(dest), "init", "-q", "--bare", "-b", "main")
    git(str(dest), "fetch", "-q", "--no-tags", str(Path(repo).resolve()), f"{sha}:refs/heads/main")
    return str(dest)


def leaks(repo: str, compute: Callable[[str], pd.DataFrame], shas: Iterable[str], workdir: Path) -> list[Leak]:
    """`compute(repo)` returns one row per change with a `sha` column. Comparison is exact; NaN equals NaN."""
    shas = list(shas)
    with ThreadPoolExecutor(8) as pool:  # cuts are independent and mostly wait for git
        whole = pool.submit(compute, repo)
        cuts = list(pool.map(lambda s: compute(cut_clone(repo, s, Path(workdir) / s)), shas))
    full = whole.result().set_index("sha")
    out = []
    for sha, cut in zip(shas, cuts, strict=True):
        cut = cut.set_index("sha")
        a, b = full.loc[sha], cut.loc[sha]
        for col in full.columns:
            if not (a[col] == b[col] or (pd.isna(a[col]) and pd.isna(b[col]))):
                out.append(Leak(sha, col, a[col], b[col]))
    return out
