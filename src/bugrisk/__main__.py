"""python -m bugrisk mine repos/click --out data/click
python -m bugrisk baseline data/click"""
from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path

import pandas as pd

from .evaluate import evaluate
from .gitio import first_parent_history, git, is_prod_code
from .szz import is_branch_merge, run_szz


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


def main() -> None:
    ap = argparse.ArgumentParser(prog="bugrisk")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mine")
    m.add_argument("repo")
    m.add_argument("--out", required=True)
    m.add_argument("--variant", choices=["ag", "r"], default="r")
    b = sub.add_parser("baseline")
    b.add_argument("data")
    a = ap.parse_args()

    if a.cmd == "mine":
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        history = first_parent_history(a.repo)
        changes = change_table(a.repo, history)
        res = run_szz(a.repo, history, a.variant)
        links = pd.DataFrame([asdict(x) for x in res.links],
                             columns=["fix_sha", "fix_time", "inducing_sha", "path", "n_lines"])
        changes.to_csv(out / "changes.csv", index=False)
        links.to_csv(out / "links.csv", index=False)
        print(f"landed={len(history)} code_changes={len(changes)} "
              f"inducing={links.inducing_sha.nunique()} {asdict(res.stats)}")
    else:
        d = Path(a.data)
        ch, lk = pd.read_csv(d / "changes.csv"), pd.read_csv(d / "links.csv")
        scorers = {
            "churn": lambda tr, y, te: (te.added + te.deleted).to_numpy(float),
        }
        for name, fn in scorers.items():
            t = evaluate(ch, lk, fn)
            print(f"\n[{name}]\n{t.round(3).to_string(index=False)}")
            print(f"mean base={t.base_rate.mean():.3f} p@10%={t.precision_at_k.mean():.3f}")


if __name__ == "__main__":
    main()
