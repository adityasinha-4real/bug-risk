"""SZZ: link bug-fixing changes to the changes that introduced the bug.

Unit = first-parent change, because that is what a merged PR is. `git blame --first-parent`
attributes lines to the landing change, not to a commit inside the PR branch.

Variants
  ag     every change that last touched a deleted/modified code line
         (whitespace, blank, comment and docstring lines ignored)
  r      only the most recent of those candidates (R-SZZ)

Known blind spot: a fix that only ADDS lines has nothing to blame. We count these, not hide them.
"""
from __future__ import annotations

import ast
import re
import warnings
from collections import defaultdict
from dataclasses import dataclass, field

from .gitio import EMPTY_TREE, Commit, git, is_prod_code

_FIX = re.compile(r"\b(fix(e[sd])?|bug(fix)?|regression|crash(es|ed)?|closes? #\d+|resolves? #\d+)\b", re.I)
_NOT_FIX = re.compile(
    r"\b(typos?|docs?|documentation|changelog|lint(ing)?|flake8|mypy|typing|ci|readme|spelling|"
    r"formatting|pre-commit|release|bump|tests?)\b",
    re.I,
)
_BRANCH_MERGE = re.compile(r"(automated )?merged? (branch|branches|remote|with|in|from|\S+ into|['\"]|\S+/\S+)\b|"
                           r"automated merge|merge ['\"]", re.I)
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+")
_BLAME = re.compile(r"^([0-9a-f]{40}) \d+ (\d+)")


@dataclass(frozen=True)
class Link:
    fix_sha: str
    fix_time: int
    inducing_sha: str
    path: str
    n_lines: int


@dataclass
class SZZStats:
    fixes: int = 0
    skipped_large: int = 0
    no_blameable_lines: int = 0  # includes add-only ("ghost") fixes
    linked_fixes: int = 0


@dataclass
class SZZResult:
    links: list[Link] = field(default_factory=list)
    stats: SZZStats = field(default_factory=SZZStats)


def headline(message: str) -> str:
    """The human title. For GitHub merge commits that is the PR title, not 'Merge pull request'."""
    lines = [x.strip() for x in message.splitlines() if x.strip()]
    if lines and lines[0].startswith("Merge pull request") and len(lines) > 1:
        return lines[1]
    return lines[0] if lines else ""


def is_branch_merge(message: str) -> bool:
    """Syncing or releasing a branch. Huge, not a PR, and it absorbs blame for everything it carries."""
    title = headline(message)
    # "Merged in user/repo/branch (pull request #72)" is how Bitbucket recorded a real PR.
    return bool(_BRANCH_MERGE.match(title)) and "(pull request #" not in title


def is_fix(message: str) -> bool:
    title = headline(message)
    return bool(_FIX.search(title)) and not _NOT_FIX.search(title)


def deleted_lines(repo: str, commit: Commit) -> dict[str, list[int]]:
    """{old_path: [old line numbers]} removed or modified by this change, ignoring whitespace."""
    if commit.parent == EMPTY_TREE:
        return {}
    diff = git(repo, "diff", "-U0", "-w", "-M", "--no-color", "--no-ext-diff", "--src-prefix=a/",
               "--dst-prefix=b/", commit.parent, commit.sha, "--", "*.py")
    out: dict[str, list[int]] = defaultdict(list)
    path, remaining_old, remaining_new = None, 0, 0
    for line in diff.split("\n"):
        # Inside a hunk body: count lines down so '--- x' content is never read as a header.
        if remaining_old and line.startswith("-"):
            remaining_old -= 1
            continue
        if remaining_new and line.startswith("+"):
            remaining_new -= 1
            continue
        if line.startswith("--- "):
            name = line[4:].rstrip("\t").strip('"')
            path = name[2:] if name.startswith("a/") else None
        elif m := _HUNK.match(line):
            start, count = int(m[1]), int(m[2] or 1)
            new = re.search(r"\+\d+(?:,(\d+))?", line)
            remaining_old, remaining_new = count, int(new[1] or 1)
            if path and count and is_prod_code(path):
                out[path].extend(range(start, start + count))
    return dict(out)


def code_lines(source: str) -> set[int]:
    """1-based lines that carry code: not blank, not a pure comment, not inside a docstring."""
    lines = {i for i, s in enumerate(source.split("\n"), 1) if s.strip() and not s.strip().startswith("#")}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # old code is full of invalid escapes
            tree = ast.parse(source)
    except (SyntaxError, ValueError):  # e.g. Python 2 history
        return lines
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            value = first.value if isinstance(first, ast.Expr) else None
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                lines -= set(range(first.lineno, first.end_lineno + 1))
    return lines


def _ranges(nums: list[int]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for n in sorted(set(nums)):
        if out and n == out[-1][1] + 1:
            out[-1] = (out[-1][0], n)
        else:
            out.append((n, n))
    return out


def blame(repo: str, rev: str, path: str, nums: list[int]) -> dict[int, str]:
    args = [f"-L{a},{b}" for a, b in _ranges(nums)]
    raw = git(repo, "blame", "--first-parent", "-w", "-M", "--porcelain", *args, rev, "--", path)
    return {int(m[2]): m[1] for line in raw.split("\n") if (m := _BLAME.match(line))}


def run_szz(repo: str, history: list[Commit], variant: str = "r", max_files: int = 20) -> SZZResult:
    if variant not in {"ag", "r"}:
        raise ValueError(variant)
    order = {c.sha: i for i, c in enumerate(history)}
    res = SZZResult()
    for c in history:
        if not is_fix(c.message):
            continue
        res.stats.fixes += 1
        touched = deleted_lines(repo, c)
        if len(touched) > max_files:  # sweeping change labelled "fix": too noisy to blame
            res.stats.skipped_large += 1
            continue
        found: dict[tuple[str, str], int] = defaultdict(int)
        for path, nums in touched.items():
            keep = code_lines(git(repo, "show", f"{c.parent}:{path}"))
            nums = [n for n in nums if n in keep]
            if nums:
                for sha in blame(repo, c.parent, path, nums).values():
                    if sha in order:
                        found[(sha, path)] += 1
        if not found:
            res.stats.no_blameable_lines += 1
            continue
        if variant == "r":
            latest = max((s for s, _ in found), key=order.__getitem__)
            found = {k: v for k, v in found.items() if k[0] == latest}
        res.stats.linked_fixes += 1
        res.links += [Link(c.sha, c.time, s, p, n) for (s, p), n in found.items()]
    return res
