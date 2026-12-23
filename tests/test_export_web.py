import importlib.util
import json
from pathlib import Path

from test_report import results
from test_score import other

from bugrisk.models import RepoData
from bugrisk.report import render

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("export_web", ROOT / "scripts" / "export_web.py")
export_web = importlib.util.module_from_spec(spec)
spec.loader.exec_module(export_web)


def test_results_json_carries_every_number_and_the_status():
    out = export_web.results_json(results())
    assert out["status"] == "labels not yet audited, holdout pending"
    assert out["wins"] == 0 and out["pairs"] == 2 and out["mean"]["churn"] == 0.25
    assert [h["repo"] for h in out["holdout"]] and all(h["result"] is None for h in out["holdout"])
    assert json.loads(json.dumps(out)) == out


def test_change_list_is_scored_by_a_model_that_never_saw_it():
    d = other(n=700)
    known = RepoData(d.changes, d.links)
    rows = export_web.scored("scrapy", known, [other(seed=1)], {s: "Title" for s in d.changes.sha})
    newest = d.changes.sha.iloc[-export_web.LATEST:]
    assert {r["sha"] for r in rows} == set(newest) and all(0 <= r["percentile"] <= 100 for r in rows)
    assert [r["percentile"] for r in rows] == sorted((r["percentile"] for r in rows), reverse=True)

    # Changing anything about the listed changes' own labels must not move their scores.
    cut = d.changes.time.iloc[-export_web.LATEST]
    past_only = RepoData(d.changes, d.links[d.links.fix_time < cut])
    assert export_web.scored("scrapy", past_only, [other(seed=1)], {s: "Title" for s in d.changes.sha}) == rows


def test_committed_report_and_site_data_match_the_results():
    """Nobody edited a number by hand, and nobody forgot to regenerate."""
    dev = json.loads((ROOT / "reports" / "dev.json").read_text(encoding="utf-8"))
    assert render(dev) == (ROOT / "reports" / "dev.md").read_text(encoding="utf-8")
    assert export_web.results_json(dev) == json.loads((ROOT / "web/data/results.json").read_text(encoding="utf-8"))
