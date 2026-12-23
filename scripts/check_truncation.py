"""P2.1 on the real dev repos: a few seeded changes per repo, every feature group, against real cut clones."""
from __future__ import annotations

import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

from bugrisk.features import build
from bugrisk.mining import DEV_REPOS, load_mined
from bugrisk.truncation import leaks

ROOT = Path(__file__).resolve().parents[1]
PER_REPO, SEED = 3, 0


def one(name: str) -> tuple[list[str], int]:
    changes = load_mined(ROOT / "data" / name / "r")[0]
    shas = list(changes.sha.iloc[len(changes) // 2:].sample(PER_REPO, random_state=SEED))

    def compute(repo: str) -> pd.DataFrame:
        return build(repo, only=set(shas))

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        return [f"{name} {x}" for x in leaks(str(ROOT / "repos" / name), compute, shas, Path(tmp))], len(shas)


def main() -> int:
    bad = 0
    with ProcessPoolExecutor(4) as pool:
        for name, (found, n) in zip(DEV_REPOS, pool.map(one, DEV_REPOS), strict=True):
            print(f"{name}: {n} changes, {len(found)} differences", *found, sep="\n  ", flush=True)
            bad += len(found)
    return int(bad > 0)


if __name__ == "__main__":
    sys.exit(main())
