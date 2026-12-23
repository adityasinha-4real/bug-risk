# bugrisk
Ranks incoming PRs by bug risk, learned from git history. See SPEC.md and PLAN.md.

**Status: labels not yet audited, holdout pending.** On the dev repos no model clearly beats ranking by lines changed.
The numbers are in [reports/dev.md](reports/dev.md).

    py -3.11 -m venv .venv
    .venv\Scripts\python -m pip install -e ".[dev,ml]"      # Linux/macOS: .venv/bin/python
    .venv\Scripts\python scripts/check_frozen.py            # verify, with the next two
    .venv\Scripts\python -m ruff check .
    .venv\Scripts\python -m pytest -q

Rebuild everything, in this order:

    .venv\Scripts\python scripts/mine_all.py                # clone and label the 4 dev repos
    .venv\Scripts\python scripts/build_features.py
    .venv\Scripts\python scripts/check_truncation.py        # features do not see the future
    .venv\Scripts\python scripts/run_experiments.py         # reports/dev.md, dev.json, experiments.csv
    .venv\Scripts\python scripts/replay_check.py            # PR features equal training features
    .venv\Scripts\python scripts/export_web.py              # web/data/*.json
    cd web && npm install && npm run build                  # static site in web/out

The GitHub App is described in [docs/APP.md](docs/APP.md).
The label audit is `reports/audit.csv`. `python scripts/audit_view.py` writes `reports/audit.html`, a local page that shows
each link's diffs and takes y/n answers. Replace `reports/audit.csv` with its export, then run
`python -m bugrisk audit reports/audit.csv`.
