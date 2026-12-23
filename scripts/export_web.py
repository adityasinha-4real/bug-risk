"""Write web/data/*.json for the dashboard. The site shows these files and has no numbers of its own."""
from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from bugrisk.experiments import STATUS
from bugrisk.gitio import first_parent_history
from bugrisk.mining import DEV_REPOS
from bugrisk.models import RepoData, load_repo
from bugrisk.report import verdict
from bugrisk.score import fit_profile, score_features
from bugrisk.szz import headline

ROOT = Path(__file__).resolve().parents[1]
LATEST = 25
HOLDOUT = ["scikit-learn/scikit-learn", "aio-libs/aiohttp", "django/django"]  # SPEC.md; not opened before Phase 4


def results_json(d: dict) -> dict:
    final, rows = d["final"], [c for c in d["comparisons"] if c["labels"] == "r"]
    names = list(rows[0]["models"])
    verdicts = [verdict(m) for c in rows for m in c["models"].values()]
    return dict(
        status=d["status"], final=final, models=names, pairs=len(verdicts), wins=verdicts.count("better"),
        losses=verdicts.count("worse"), n_configs=d["n_configs"], rerun_spread=d["rerun_spread"],
        repos=[dict(repo=c["repo"], slug=DEV_REPOS.get(c["repo"], c["repo"]), base=c["base"], churn=c["churn"]["p"],
                    models={n: dict({k: m[k] for k in ("p", "diff", "low", "high")}, verdict=verdict(m))
                            for n, m in c["models"].items()}) for c in rows],
        mean=dict(base=float(np.mean([c["base"] for c in rows])), churn=float(np.mean([c["churn"]["p"] for c in rows])),
                  models={n: float(np.mean([c["models"][n]["p"] for c in rows])) for n in names}),
        ghosts=[min(g := [m["no_blameable_lines"] / m["fixes"] for m in d["mining"].values()]), max(g)],
        holdout=[dict(repo=h, result=None) for h in HOLDOUT])


def scored(name: str, d: RepoData, others: list[RepoData], titles: dict[str, str]) -> list[dict]:
    """The latest landed changes, replayed as PRs. The model is fitted on what was known before the first of them."""
    changes = d.changes.sort_values("time", kind="stable")
    new = changes.tail(LATEST)
    cutoff = int(new.time.iloc[0])
    p = fit_profile(changes[changes.time < cutoff].reset_index(drop=True), d.links, others, cutoff - 1)
    rows = []
    for _, x in new.iterrows():
        s = score_features(x, x.sha, p)
        rows.append(dict(repo=name, sha=x.sha, title=titles[x.sha], percentile=s.percentile, reasons=s.reasons,
                         date=pd.Timestamp(x.time, unit="s").strftime("%Y-%m-%d"), compared_with=s.compared_with,
                         url=f"https://github.com/{DEV_REPOS[name]}/commit/{x.sha}"))
    return sorted(rows, key=lambda r: -r["percentile"])


def one(name: str) -> list[dict]:
    titles = {c.sha: headline(c.message) for c in first_parent_history(str(ROOT / "repos" / name))}
    return scored(name, load_repo(ROOT / "data" / name),
                  [load_repo(ROOT / "data" / r) for r in DEV_REPOS if r != name], titles)


def main() -> None:
    out = ROOT / "web" / "data"
    out.mkdir(parents=True, exist_ok=True)
    dev = json.loads((ROOT / "reports" / "dev.json").read_text(encoding="utf-8"))
    with ProcessPoolExecutor(len(DEV_REPOS)) as pool:
        rows = [r for part in pool.map(one, DEV_REPOS) for r in part]
    for file, data in [("results", results_json(dev)),
                       ("changes", dict(status=STATUS, latest=LATEST, repos=list(DEV_REPOS), changes=rows))]:
        (out / f"{file}.json").write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"results.json, and changes.json with {len(rows)} changes")


if __name__ == "__main__":
    main()
