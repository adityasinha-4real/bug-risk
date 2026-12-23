"""Landed changes with per-file detail, for the feature code. A PR is turned into the same `Change`."""
from __future__ import annotations

import subprocess
import time as clock
from dataclasses import dataclass, field

from .gitio import EMPTY_TREE, git, is_prod_code

ZERO = "0" * 40
_DIFF = ["--raw", "--numstat", "--no-abbrev", "--no-renames", "--no-ext-diff", "--no-textconv"]
_RENAMES = ["-M", "-l1000", "--diff-filter=R", "--name-status", "--no-ext-diff"]
_PY = ["--", "*.py"]


@dataclass(frozen=True)
class FileDelta:
    path: str
    added: int
    deleted: int
    old_blob: str  # ZERO if the file is new
    new_blob: str  # ZERO if the file is removed


@dataclass
class Change:
    sha: str
    parent: str
    time: int
    author: str  # raw "Name <email>"; mailmap is applied later, as it stood before this change
    message: str
    files: list[FileDelta] = field(default_factory=list)  # every .py file, tests included
    renames: dict[str, str] = field(default_factory=dict)  # new path -> old path
    mailmap: str | None = None  # blob of .mailmap as it stood BEFORE this change

    @property
    def prod(self) -> list[FileDelta]:
        return [f for f in self.files if is_prod_code(f.path)]


def _parse_files(lines: list[str]) -> list[FileDelta]:
    blobs, sizes = {}, {}
    for line in filter(None, lines):
        if line.startswith(":"):
            meta, path = line.split("\t", 1)
            _, _, old, new, _ = meta.split(" ")
            blobs[path] = (old, new)
        else:
            a, d, path = line.split("\t", 2)
            if a != "-":
                sizes[path] = (int(a), int(d))
    return [FileDelta(p, *sizes[p], *blobs[p]) for p in blobs if p in sizes]


def _parse_renames(lines: list[str]) -> dict[str, str]:
    return {new: old for _, old, new in (x.split("\t") for x in lines if x)}


def load_changes(repo: str, ref: str = "HEAD") -> list[Change]:
    """All first-parent changes, oldest first. Author of a merge is the author of the merged branch's last commit:
    that is the PR author, while the merge commit itself is authored by whoever pressed the button."""
    raw = git(repo, "log", "--first-parent", "--reverse", "-z", "--format=%H%x1f%P%x1f%an <%ae>%x1f%ct%x1f%B", ref)
    everyone = dict(x.split("\x1f") for x in git(repo, "log", "--format=%H%x1f%an <%ae>", ref).splitlines() if x)
    out = []
    for rec in raw.split("\0"):
        if not rec.strip():
            continue
        sha, parents, author, ts, msg = rec.split("\x1f", 4)
        ps = parents.split()
        out.append(Change(sha.strip(), ps[0] if ps else EMPTY_TREE, int(ts),
                          everyone.get(ps[1], author) if len(ps) > 1 else author, msg.strip()))
    by_sha = {c.sha: c for c in out}
    walk = ["log", "--first-parent", "-m", "--format=%x1e%H"]
    for rec in git(repo, *walk, *_DIFF, ref, *_PY).split("\x1e")[1:]:
        sha, *lines = rec.strip("\n").split("\n")
        by_sha[sha].files = _parse_files(lines)
    for rec in git(repo, *walk, *_RENAMES, ref, *_PY).split("\x1e")[1:]:
        sha, *lines = rec.strip("\n").split("\n")
        by_sha[sha].renames = _parse_renames(lines)
    maps = {}
    for rec in git(repo, *walk, "--raw", "--no-abbrev", "--no-renames", ref, "--", ".mailmap").split("\x1e")[1:]:
        sha, *lines = rec.strip("\n").split("\n")
        maps[sha] = next(x for x in lines if x.startswith(":")).split(" ")[3]
    current = None
    for c in out:
        c.mailmap = current
        if c.sha in maps:
            current = None if maps[c.sha] == ZERO else maps[c.sha]
    return out


def merged_tree(repo: str, base: str, head: str) -> str:
    """The tree that merging would land. Plumbing only: nothing is checked out and no PR code runs."""
    out = subprocess.run(["git", "-C", str(repo), "merge-tree", "--write-tree", base, head], capture_output=True)
    if out.returncode == 0:
        return out.stdout.decode().split()[0]
    if out.returncode == 1:  # conflicts: there is no landed tree yet, so describe the branch itself
        return head
    raise RuntimeError(f"git merge-tree: {out.stderr.decode(errors='replace')[:300]}")


def pr_change(repo: str, base: str, head: str, now: int | None = None, title: str = "") -> Change:
    """The change that merging `head` into `base` would land, in the same shape as a landed one."""
    tree = merged_tree(repo, base, head)
    old = git(repo, "merge-base", base, head).strip() if tree == head else base
    author = git(repo, "log", "-1", "--format=%an <%ae>", head).strip()
    c = Change(head, base, int(clock.time()) if now is None else now, author, title)
    c.mailmap = git(repo, "ls-tree", "--format=%(objectname)", base, "--", ".mailmap").strip() or None
    c.files = _parse_files(git(repo, "diff", *_DIFF, old, tree, *_PY).split("\n"))
    c.renames = _parse_renames(git(repo, "diff", *_RENAMES, old, tree, *_PY).split("\n"))
    return c
