"""Every configuration that gets evaluated on the dev repos, and the log of all of them."""
from __future__ import annotations

import json
import os
import subprocess
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .analysis import paired_bootstrap, within_churn_quartiles
from .evaluate import evaluate, folds
from .features import GROUPS
from .mining import DEV_REPOS
from .models import FEATURES, GRIDS, SEED, churn_scorer, load_repo, pooled_scorer, repo_scorer

STATUS = "labels not yet audited, holdout pending"
MODELS = [(learner, scope) for scope in ("repo", "pooled") for learner in ("logistic", "xgboost")]
LEAK_P = 0.8  # CLAUDE.md: above this, assume leakage


@dataclass(frozen=True)
class Config:
    repo: str
    labels: str  # SZZ variant, "r" or "ag"
    model: str  # churn, logistic or xgboost
    scope: str = "-"  # repo: trained on this repo. pooled: plus the other dev repos, rank-normalised
    dropped: str = "-"  # feature group left out

    @property
    def name(self) -> str:
        return self.model if self.model == "churn" else f"{self.model}/{self.scope}"


def run(data: Path, c: Config) -> dict:
    """Evaluate one configuration through the frozen harness, keeping its scores for the paired analysis."""
    d = load_repo(data / c.repo, c.labels)
    features = [f for f in FEATURES if c.dropped == "-" or f not in GROUPS[c.dropped].columns]
    if c.model == "churn":
        scorer = churn_scorer
    elif c.scope == "repo":
        scorer = repo_scorer(c.model, features)
    else:
        scorer = pooled_scorer(c.model, [load_repo(data / r, c.labels) for r in DEV_REPOS if r != c.repo], features)
    scores = []

    def keep(train, y, test):
        scores.append(np.asarray(scorer(train, y, test), float))
        return scores[-1]

    t = evaluate(d.changes, d.links, keep)
    return dict(config=c, scores=scores, base=float(t.base_rate.mean()), p=float(t.precision_at_k.mean()),
                folds=[dict(cutoff=str(r.cutoff), n_train=int(r.n_train), n_test=int(r.n_test), k=int(r.k),
                            positives=int(r.positives), base=float(r.base_rate), p=float(r.precision_at_k))
                       for r in t.itertuples()])


def _run(args):
    return run(*args)


def log_runs(path: Path, results: list[dict], root: Path) -> int:
    """Append to experiments.csv. A rerun that reproduces a logged row exactly is not logged twice."""
    commit = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    new = pd.DataFrame([dict(
        run_at=now, commit=commit.stdout.strip(), **asdict(r["config"]),
        grid=json.dumps(GRIDS.get(r["config"].model, [])), seed=SEED, base_rate=f"{r['base']:.4f}",
        p_at_10=f"{r['p']:.4f}", fold_p=" ".join(f"{f['p']:.3f}" for f in r["folds"]),
        positives=" ".join(str(f["positives"]) for f in r["folds"])) for r in results]).astype(str)
    old = pd.read_csv(path, dtype=str, keep_default_na=False) if path.exists() else new.iloc[:0]
    key = [c for c in new.columns if c not in ("run_at", "commit")]
    seen = set(map(tuple, old[key].to_numpy()))
    fresh = new[[tuple(r) not in seen for r in new[key].to_numpy()]]
    pd.concat([old, fresh]).to_csv(path, index=False, lineterminator="\n")
    return len(fresh)


def rerun_spread(path: Path) -> float:
    """Largest gap in p@10% between logged runs of one and the same configuration: noise that is not data."""
    log = pd.read_csv(path)
    p = log.groupby(["repo", "labels", "model", "scope", "dropped", "grid", "seed"]).p_at_10
    return float((p.max() - p.min()).max())


def alarms(results: list[dict], churn: dict[tuple[str, str], float]) -> list[str]:
    """The leakage rule in CLAUDE.md, applied to every run."""
    out = []
    for r in results:
        c, ref = r["config"], churn[r["config"].repo, r["config"].labels]
        if r["p"] > LEAK_P:
            out.append(f"{c.repo} {c.labels} {c.name}: p@10% {r['p']:.3f} is above {LEAK_P}")
        elif r["p"] >= 2 * ref:
            out.append(f"{c.repo} {c.labels} {c.name}: p@10% {r['p']:.3f} is at least double churn ({ref:.3f})")
    return out


def _compare(args) -> dict:
    """Bootstrap against churn and the size-controlled view, for one repo and label variant."""
    data, repo, variant, churn, models = args
    d = load_repo(data / repo, variant)
    fs = list(folds(d.changes, d.links))
    ys = [f.y_test for f in fs]
    quart = within_churn_quartiles(ys, churn["scores"], {n: m["scores"] for n, m in
                                                         [("churn", churn), *models.items()]})
    return dict(repo=repo, labels=variant, base=churn["base"],
                churn=dict(p=churn["p"], folds=churn["folds"]),
                models={n: dict(p=m["p"], folds=m["folds"],
                                **paired_bootstrap(ys, m["scores"], churn["scores"])) for n, m in models.items()},
                quartiles=quart.to_dict("records"))


def run_all(root: Path) -> dict:
    data, reports = root / "data", root / "reports"
    first = [Config(r, v, m, s) for r in DEV_REPOS for v in ("r", "ag") for m, s in [("churn", "-"), *MODELS]]
    first.sort(key=lambda c: c.scope != "pooled")  # slowest first
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 1) - 4)) as pool:
        done = {r["config"]: r for r in pool.map(_run, [(data, c) for c in first])}
        # Rule, fixed in advance: the learned model with the best mean p@10% over the dev repos, R-SZZ labels.
        mean = {f"{m}/{s}": float(np.mean([done[Config(r, "r", m, s)]["p"] for r in DEV_REPOS])) for m, s in MODELS}
        best = max(mean, key=mean.get)
        m, s = best.split("/")
        ablations = [Config(r, "r", m, s, g) for g in GROUPS for r in DEV_REPOS]
        done |= {r["config"]: r for r in pool.map(_run, [(data, c) for c in ablations])}
        compared = list(pool.map(_compare, [
            (data, r, v, done[Config(r, v, "churn")],
             {f"{m}/{s}": done[Config(r, v, m, s)] for m, s in MODELS}) for v in ("r", "ag") for r in DEV_REPOS]))
    results = list(done.values())
    logged = log_runs(reports / "experiments.csv", results, root)
    churn = {(c.repo, c.labels): r["p"] for c, r in done.items() if c.model == "churn"}
    mining = {r: json.loads((data / r / "r" / "stats.json").read_text(encoding="utf-8")) for r in DEV_REPOS}
    out = dict(status=STATUS, final=best, mean_p=mean, comparisons=compared, mining=mining,
               ablation=[dict(repo=c.repo, dropped=c.dropped, p=done[c]["p"], full=done[Config(c.repo, "r", m, s)]["p"])
                         for c in ablations],
               alarms=alarms(results, churn), n_configs=len(results),
               rerun_spread=rerun_spread(reports / "experiments.csv"))
    (reports / "dev.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    final = dict(learner=m, scope=s, features=FEATURES, grid=GRIDS[m], seed=SEED, threads=1, labels="r",
                 horizon_days=365, top=0.10, dev_repos=list(DEV_REPOS),
                 selected_by="best mean p@10% over the dev repos among learned models, R-SZZ labels")
    (root / "config" / "final.json").write_text(json.dumps(final, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(results)} configurations evaluated, {logged} new rows in experiments.csv, final model: {best}")
    print("\n".join(out["alarms"]) or "leakage alarms: none")
    return out
