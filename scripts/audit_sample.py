"""Draw 60 seeded random R-SZZ links (15 per dev repo) to reports/audit.csv for a human to judge.

Refuses to overwrite an existing file: it may hold hand-entered verdicts.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

from bugrisk.gitio import first_parent_history
from bugrisk.mining import DEV_REPOS, load_mined
from bugrisk.szz import headline

ROOT = Path(__file__).resolve().parents[1]
SEED, PER_REPO = 0, 15


def sample(repo: str, slug: str, links: pd.DataFrame, titles: dict[str, str]) -> pd.DataFrame:
    s = links.sample(PER_REPO, random_state=SEED)
    url = f"https://github.com/{slug}/commit/"
    return pd.DataFrame(dict(
        repo=repo, fix_sha=s.fix_sha, fix_title=s.fix_sha.map(titles), fix_url=url + s.fix_sha,
        inducing_sha=s.inducing_sha, inducing_url=url + s.inducing_sha, path=s.path,
        is_real_fix="", is_inducing="")).reset_index(drop=True)


def main() -> int:
    out = ROOT / "reports" / "audit.csv"
    if out.exists():
        print(f"{out} exists and may hold verdicts; not overwriting", file=sys.stderr)
        return 1
    parts = []
    for name, slug in DEV_REPOS.items():
        titles = {c.sha: headline(c.message) for c in first_parent_history(str(ROOT / "repos" / name))}
        parts.append(sample(name, slug, load_mined(ROOT / "data" / name / "r")[1], titles))
    df = pd.concat(parts, ignore_index=True)
    df.to_csv(out, index=False, lineterminator="\n")
    print(f"{len(df)} rows; blank verdicts: is_real_fix={(df.is_real_fix == '').sum()} "
          f"is_inducing={(df.is_inducing == '').sum()}")
    print(df.repo.value_counts().to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
