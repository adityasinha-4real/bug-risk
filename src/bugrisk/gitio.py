"""Thin git wrapper. Never executes code from the analysed repo."""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
_NON_PROD = re.compile(
    r"(^|/)(tests?|testing|docs?|examples?|benchmarks?|scripts)/|(^|/)(test_[^/]*|[^/]*_test|conftest|setup)\.py$"
)


def git(repo: str, *args: str) -> str:
    # core.quotePath=false keeps non-ASCII paths readable.
    out = subprocess.run(
        ["git", "-c", "core.quotePath=false", "-C", str(repo), *args],
        capture_output=True,
    )
    if out.returncode:
        raise RuntimeError(f"git {' '.join(args[:3])}: {out.stderr.decode(errors='replace')[:300]}")
    return out.stdout.decode("utf-8", errors="replace")


def is_prod_code(path: str) -> bool:
    return path.endswith(".py") and not _NON_PROD.search(path)


@dataclass(frozen=True)
class Commit:
    sha: str
    parent: str  # first parent, or the empty tree for a root commit
    author: str
    time: int  # committer time = when it landed
    message: str


def first_parent_history(repo: str, ref: str = "HEAD") -> list[Commit]:
    """Oldest first. One entry per change that landed on the main branch (squash or merge)."""
    raw = git(repo, "log", "--first-parent", "--reverse", "-z", "--format=%H%x1f%P%x1f%ae%x1f%ct%x1f%B", ref)
    commits = []
    for rec in raw.split("\0"):
        if not rec.strip():
            continue
        sha, parents, author, ts, msg = rec.split("\x1f", 4)
        commits.append(Commit(sha.strip(), (parents.split() or [EMPTY_TREE])[0], author.lower(), int(ts), msg.strip()))
    return commits
