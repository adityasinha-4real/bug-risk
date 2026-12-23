"""P5.1: replay 20 landed changes of the dev repos as PRs and compare their features with features.csv."""
from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

from bugrisk.history import load_changes
from bugrisk.mining import DEV_REPOS
from bugrisk.score import landed_as_pr, pr_features

ROOT = Path(__file__).resolve().parents[1]
PER_REPO, SEED = 5, 0


def one(name: str) -> list[tuple[str, bool, list[str]]]:
    repo = str(ROOT / "repos" / name)
    want = pd.read_csv(ROOT / "data" / name / "features.csv").set_index("sha")
    by_sha = {c.sha: c for c in load_changes(repo)}
    out = []
    for sha in want.iloc[len(want) // 2:].sample(PER_REPO, random_state=SEED).index:
        base, head = landed_as_pr(repo, by_sha[sha])
        got = pr_features(repo, base, head, now=by_sha[sha].time)
        # features.csv holds decimal text, so allow the last digit of a float
        diff = [f"{k}: landed {want.loc[sha, k]} PR {got[k]}" for k in want.columns
                if not (abs(got[k] - want.loc[sha, k]) < 1e-9 or (pd.isna(got[k]) and pd.isna(want.loc[sha, k])))]
        out.append((f"{name} {sha[:10]}", head != sha, diff))
    return out


def main() -> int:
    with ProcessPoolExecutor(len(DEV_REPOS)) as pool:
        rows = [r for part in pool.map(one, DEV_REPOS) for r in part]
    for name, merged, diff in rows:
        print(f"{name} ({'merged branch' if merged else 'single commit'}): {diff or 'identical'}")
    print(f"{sum(not d for *_, d in rows)} of {len(rows)} identical")
    return int(any(d for *_, d in rows))


if __name__ == "__main__":
    sys.exit(main())
