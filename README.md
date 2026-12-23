# bugrisk
Ranks incoming PRs by bug risk, learned from git history. See SPEC.md and PLAN.md.

    python -m venv .venv
    .venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
    pip install -e ".[dev,ml]"
    pytest -q
    git clone --bare --single-branch https://github.com/scrapy/scrapy repos/scrapy
    python -m bugrisk mine repos/scrapy --out data/scrapy
    python -m bugrisk baseline data/scrapy

Status: labels, evaluation harness and churn baseline work. No model yet.
