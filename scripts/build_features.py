"""Write data/<repo>/features.csv for the 4 dev repos. Rows are exactly those of changes.csv."""
from __future__ import annotations

import json
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from bugrisk.features import build
from bugrisk.history import load_changes
from bugrisk.mining import DEV_REPOS, load_mined

ROOT = Path(__file__).resolve().parents[1]


def one(name: str) -> str:
    t, repo, data = time.time(), str(ROOT / "repos" / name), ROOT / "data" / name
    head = json.loads((data / "r" / "stats.json").read_text(encoding="utf-8"))["head"]
    f = build(repo, load_changes(repo, head))
    changes = load_mined(data / "r")[0]
    if list(f.sha) != list(changes.sha):
        raise SystemExit(f"{name}: features and changes disagree on the population")
    if not (f.added + f.deleted == changes.added + changes.deleted).all():
        raise SystemExit(f"{name}: features and changes disagree on churn")
    f.to_csv(data / "features.csv", index=False)
    nan = f.isna().mean()
    return (f"{name}: {len(f)} rows, {f.shape[1] - 1} features ({time.time() - t:.0f}s); NaN share: "
            + ", ".join(f"{k} {v:.1%}" for k, v in nan[nan > 0].items()))


def main() -> None:
    names = [n for n in DEV_REPOS if (ROOT / "data" / n / "r" / "stats.json").exists()]
    with ProcessPoolExecutor(4) as pool:  # each one starts 4 more to parse files
        for line in pool.map(one, names):
            print(line, flush=True)


if __name__ == "__main__":
    main()
