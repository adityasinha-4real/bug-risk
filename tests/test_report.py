import subprocess

import pandas as pd

from bugrisk.experiments import Config, alarms, log_runs, rerun_spread
from bugrisk.report import render, signed


def model(p, diff, low, high):
    return dict(p=p, folds=[], diff=diff, low=low, high=high)


def results():
    quart = [dict(quartile=k, base_rate=0.05, churn=0.1, **{"logistic/repo": 0.2}) for k in range(1, 5)]
    comp = [dict(repo=r, labels=v, base=0.05, churn=dict(p=0.25, folds=[]), quartiles=quart,
                 models={"logistic/repo": m})
            for v in ("r", "ag") for r, m in [("one", model(0.20, -0.05, -0.08, -0.02)),
                                              ("two", model(0.24, -0.01, -0.05, 0.03))]]
    return dict(status="labels not yet audited, holdout pending", final="logistic/repo",
                mean_p={"logistic/repo": 0.22}, comparisons=comp, alarms=[], n_configs=4, rerun_spread=0.02,
                ablation=[dict(repo=r, dropped="size", p=0.1, full=0.2) for r in ("one", "two")],
                mining={"one": dict(no_blameable_lines=1, fixes=4), "two": dict(no_blameable_lines=1, fixes=2)})


def test_report_states_losses_and_status():
    md = render(results())
    assert "labels not yet audited, holdout pending" in md
    assert "| one | -5.0 [-8.0, -2.0], worse |" in md and "| two | -1.0 [-5.0, +3.0], no clear difference |" in md
    assert "**0 of 2 model and repo pairs clearly beat churn, 1 clearly lose to it.**" in md
    assert "0 of 1 models score above churn." in md and signed(-0.0001) == "+0.0"
    assert "| logistic/repo | 0 | 1 | 1 |" in md and "25.0% to 50.0%" in md


def fake(p, repo="one", model="logistic"):
    return dict(config=Config(repo, "r", model, "repo"), base=0.05, p=p, folds=[dict(p=p, positives=3)])


def test_every_run_is_logged_once(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    log = tmp_path / "e.csv"
    assert log_runs(log, [fake(0.1), fake(0.2, "two")], tmp_path) == 2
    assert log_runs(log, [fake(0.1), fake(0.3, "two")], tmp_path) == 1  # same config, new result: kept as well
    assert pd.read_csv(log).p_at_10.tolist() == [0.1, 0.2, 0.3]
    assert abs(rerun_spread(log) - 0.1) < 1e-9


def test_leakage_alarm():
    churn = {("one", "r"): 0.3}
    assert alarms([fake(0.5)], churn) == []
    assert len(alarms([fake(0.61), fake(0.81)], churn)) == 2
