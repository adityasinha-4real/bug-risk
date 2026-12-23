"""Features of a landed change, using only what was known when it landed.

One pass over history, oldest first. Each group reads its state for change c, and only then learns c.
A PR goes through the same path: learn the base branch, then read (see score.py). That is what makes
training and serving match.
"""
from __future__ import annotations

import subprocess
from collections import Counter
from collections.abc import Iterable
from math import log2, nan
from posixpath import dirname

import pandas as pd

from .complexity import blob_complexity
from .history import ZERO, Change, load_changes
from .szz import is_branch_merge, is_fix

DAY = 86_400


class Identities:
    """Who is who, by the .mailmap in force at a given time. HEAD's mailmap would leak later merges of identities."""

    def __init__(self, repo: str, raws: Iterable[str]):
        self.repo, self.raws, self.maps = repo, sorted(set(raws)), {}

    def table(self, blob: str | None) -> dict[str, str]:
        if blob not in self.maps:
            names = self.raws
            if blob:
                out = subprocess.run(
                    ["git", "-C", self.repo, "-c", f"mailmap.blob={blob}", "check-mailmap", "--stdin"],
                    input="\n".join(names).encode() + b"\n", capture_output=True, check=True)
                names = out.stdout.decode("utf-8", errors="replace").splitlines()
            self.maps[blob] = {raw: name.rsplit("<", 1)[-1].rstrip(">").lower()
                               for raw, name in zip(self.raws, names, strict=True)}
        return self.maps[blob]


class Past:
    """Everything that landed before the change being read. Shared by the groups."""

    def __init__(self, repo: str, changes: list[Change]):
        self.repo = repo
        self.identities = Identities(repo, (c.author for c in changes))
        self.landed: list[Change] = []
        self.fix: list[bool] = []
        self.by_author: dict[str, list[int]] = {}  # raw author -> positions in `landed`
        self.logs: list[list[int]] = []  # file id -> positions in `landed`
        self.id_of: dict[str, int] = {}  # current path -> file id; follows renames

    def file_id(self, c: Change, path: str) -> int | None:
        return self.id_of.get(c.renames.get(path, path))

    def file_logs(self, c: Change) -> list[list[int]]:
        """One log per production file of c. Both sides of a rename are one file. A new file has an empty log."""
        ids = {f.path: self.file_id(c, f.path) for f in c.prod}
        return [self.logs[i] for i in {i for i in ids.values() if i is not None}] + [
            [] for i in ids.values() if i is None]

    def learn(self, c: Change) -> None:
        pos = len(self.landed)
        self.landed.append(c)
        self.fix.append(is_fix(c.message))
        self.by_author.setdefault(c.author, []).append(pos)
        moved = {new: self.id_of.pop(old) for new, old in c.renames.items() if old in self.id_of}
        self.id_of.update(moved)
        gone = set(c.renames.values())
        for f in c.files:
            if f.path in gone and f.path not in self.id_of:
                continue  # the old side of a rename: logged under the new path
            if f.path not in self.id_of:
                self.id_of[f.path] = len(self.logs)
                self.logs.append([])
            self.logs[self.id_of[f.path]].append(pos)
        self.just_landed = {self.id_of[f.path] for f in c.files if f.path in self.id_of}
        for f in c.files:
            if f.new_blob == ZERO:
                self.id_of.pop(f.path, None)  # deleted: a later file with this name starts afresh


class Group:
    columns: list[str] = []

    def __init__(self, past: Past, targets: list[Change]):
        self.past = past

    def read(self, c: Change) -> dict[str, float]:
        """Features of c. Must not depend on anything learned from c or later."""
        raise NotImplementedError

    def learn(self, c: Change) -> None:
        """c has landed, and `past` has already learned it."""


class Size(Group):
    """added/deleted/files match changes.csv. Entropy is Shannon entropy (bits) of changed lines across files."""
    columns = ["added", "deleted", "files", "dirs", "entropy"]

    def read(self, c):
        prod = c.prod
        churn = [f.added + f.deleted for f in prod if f.added + f.deleted]
        total = sum(churn)
        return dict(added=sum(f.added for f in prod), deleted=sum(f.deleted for f in prod), files=len(prod),
                    dirs=len({dirname(f.path) for f in prod}),
                    entropy=sum(n / total * log2(total / n) for n in churn))


class Author(Group):
    """Identities are resolved with the mailmap as it stood before c. Days are NaN on a first contribution."""
    columns = ["author_changes", "author_file_changes", "author_days_since_last"]

    def read(self, c):
        past = self.past
        who = past.identities.table(c.mailmap)
        mine = {i for raw, log in past.by_author.items() if who[raw] == who[c.author] for i in log}
        last = max((past.landed[i].time for i in mine), default=None)
        return dict(author_changes=len(mine),
                    author_file_changes=len(mine & set().union(*past.file_logs(c))),
                    author_days_since_last=nan if last is None else max(0.0, (c.time - last) / DAY))


class FileHistory(Group):
    """Per production file of c, then max and mean over them. New files count as 0 everywhere."""
    columns = ["file_changes_max", "file_changes_mean", "file_authors_max", "file_authors_mean",
               "file_age_days_mean", "file_fixes_max", "file_fixes_mean"]

    def read(self, c):
        past, logs = self.past, self.past.file_logs(c)
        who = past.identities.table(c.mailmap)
        changes = [len(x) for x in logs]
        authors = [len({who[past.landed[i].author] for i in x}) for x in logs]
        fixes = [sum(past.fix[i] for i in x) for x in logs]
        ages = [max(0.0, (c.time - past.landed[x[0]].time) / DAY) if x else 0.0 for x in logs]
        n = len(logs)
        return dict(file_changes_max=max(changes), file_changes_mean=sum(changes) / n,
                    file_authors_max=max(authors), file_authors_mean=sum(authors) / n,
                    file_age_days_mean=sum(ages) / n, file_fixes_max=max(fixes), file_fixes_mean=sum(fixes) / n)


class Coupling(Group):
    """Files that usually change with the files of c but are absent from it. Test files count as partners.
    Changes to more than MAX_FILES files say nothing about coupling and are not learned."""
    columns = ["missing_coupled"]
    SUPPORT, CONFIDENCE, MAX_FILES = 5, 0.5, 30

    def __init__(self, past, targets):
        super().__init__(past, targets)
        self.seen: Counter[int] = Counter()
        self.together: dict[int, Counter[int]] = {}

    def missing(self, c: Change) -> list[int]:
        """File ids, most often seen together first."""
        ids = {self.past.file_id(c, f.path) for f in c.files}
        alive = set(self.past.id_of.values())
        best: Counter[int] = Counter()
        for f in c.prod:
            a = self.past.file_id(c, f.path)
            for b, n in self.together.get(a, {}).items():
                if n >= self.SUPPORT and n / self.seen[a] >= self.CONFIDENCE and b not in ids and b in alive:
                    best[b] = max(best[b], n)
        return [b for b, _ in best.most_common()]

    def read(self, c):
        return dict(missing_coupled=len(self.missing(c)))

    def learn(self, c):
        """Runs after `past` has learned c, so new files have an id."""
        ids = self.past.just_landed
        if len(ids) > self.MAX_FILES:
            return
        for a in ids:
            self.seen[a] += 1
            self.together.setdefault(a, Counter()).update(b for b in ids if b != a)


class Complexity(Group):
    """Cyclomatic complexity summed over the production files of c. NaN if any of them does not parse."""
    columns = ["complexity_before", "complexity_delta"]

    def __init__(self, past, targets):
        super().__init__(past, targets)
        self.cc = blob_complexity(past.repo, {b for c in targets for f in c.prod for b in (f.old_blob, f.new_blob)})

    def read(self, c):
        before = sum(self.cc[f.old_blob] for f in c.prod)
        return dict(complexity_before=before, complexity_delta=sum(self.cc[f.new_blob] for f in c.prod) - before)


GROUPS: dict[str, type[Group]] = {
    "size": Size, "author": Author, "file_history": FileHistory, "coupling": Coupling, "complexity": Complexity}


def in_population(c: Change) -> bool:
    return bool(c.prod) and not is_branch_merge(c.message)


def build(repo: str, changes: list[Change] | None = None, only: set[str] | None = None) -> pd.DataFrame:
    """One row per change in the population (the same rows as changes.csv), or just for the shas in `only`."""
    changes = load_changes(repo) if changes is None else changes
    targets = [c for c in changes if in_population(c) and (only is None or c.sha in only)]
    wanted = {c.sha for c in targets}
    past = Past(repo, changes)
    active = [g(past, targets) for g in GROUPS.values()]
    rows = []
    for c in changes:
        if c.sha in wanted:
            rows.append({"sha": c.sha, **{k: v for g in active for k, v in g.read(c).items()}})
        past.learn(c)
        for g in active:
            g.learn(c)
    return pd.DataFrame(rows, columns=["sha", *(k for g in active for k in g.columns)])
