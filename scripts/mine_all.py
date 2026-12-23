"""Clone the 4 dev repos to repos/ and mine both SZZ variants to data/<repo>/<variant>/. Finished repos are skipped.

Holdout repos are deliberately absent (SPEC.md): they are a human step in Phase 4.
"""
from __future__ import annotations

import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from bugrisk.evaluate import folds
from bugrisk.gitio import first_parent_history
from bugrisk.mining import DEV_REPOS, change_table, load_mined, write_mined
from bugrisk.szz import latest_only, run_szz

ROOT = Path(__file__).resolve().parents[1]


def clone(name: str) -> Path:
    dest = ROOT / "repos" / name
    if not dest.exists():
        part = dest.with_name(f"{name}.{int(time.time())}.part")  # a half clone never looks finished
        subprocess.run(["git", "clone", "-q", "--bare", "--single-branch",
                        f"https://github.com/{DEV_REPOS[name]}", str(part)], check=True)
        part.rename(dest)
    return dest


def mine_repo(repo: Path, out: Path) -> bool:
    """False if both variants were already finished."""
    if all((out / v / "stats.json").exists() for v in ("ag", "r")):
        return False
    history = first_parent_history(str(repo))
    changes = change_table(str(repo), history)
    ag = run_szz(str(repo), history, "ag")
    write_mined(out / "ag", changes, ag, history)
    write_mined(out / "r", changes, latest_only(ag, history), history)
    return True


def summary() -> pd.DataFrame:
    rows = []
    for name in DEV_REPOS:
        for v in ("r", "ag"):
            d = ROOT / "data" / name / v
            s = json.loads((d / "stats.json").read_text(encoding="utf-8"))
            pos = [int(f.y_test.sum()) for f in folds(*load_mined(d))]
            rows.append(dict(repo=name, variant=v, changes=s["code_changes"], fixes=s["fixes"],
                             linked=s["linked_fixes"], no_blameable=s["no_blameable_lines"],
                             too_large=s["skipped_large"], positives_per_fold=" ".join(map(str, pos)),
                             mean=sum(pos) / len(pos)))
    return pd.DataFrame(rows)


def one(name: str) -> None:
    t = time.time()
    fresh = mine_repo(clone(name), ROOT / "data" / name)
    print(f"{name}: {'mined' if fresh else 'already finished, skipped'} ({time.time() - t:.0f}s)", flush=True)


def main() -> None:
    (ROOT / "repos").mkdir(exist_ok=True)
    with ThreadPoolExecutor(len(DEV_REPOS)) as pool:
        list(pool.map(one, DEV_REPOS))
    print(summary().to_string(index=False))


if __name__ == "__main__":
    main()
