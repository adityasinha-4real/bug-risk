import importlib.util
from pathlib import Path

import pandas as pd
import pytest

from bugrisk.__main__ import main
from bugrisk.audit import audit, wilson

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("audit_sample", ROOT / "scripts" / "audit_sample.py")
audit_sample = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit_sample)


def test_sample_is_seeded_distinct_and_has_empty_verdicts():
    links = pd.DataFrame(dict(fix_sha=[f"f{i}" for i in range(40)], fix_time=range(40),
                              inducing_sha=[f"b{i}" for i in range(40)], path="a.py", n_lines=1))
    titles = {f"f{i}": f"Fix {i}" for i in range(40)}
    a = audit_sample.sample("scrapy", "scrapy/scrapy", links, titles)
    b = audit_sample.sample("scrapy", "scrapy/scrapy", links, titles)
    assert a.equals(b) and len(a) == 15 and not a.duplicated().any()
    assert (a.is_real_fix == "").all() and (a.is_inducing == "").all()
    r = a.iloc[0]
    assert r.fix_url == f"https://github.com/scrapy/scrapy/commit/{r.fix_sha}" and r.fix_title == titles[r.fix_sha]
    assert r.inducing_url.endswith(links.set_index("fix_sha").inducing_sha[r.fix_sha])


def filled(tmp_path, real, inducing):
    p = tmp_path / "a.csv"
    pd.DataFrame(dict(repo=["x"] * len(real), is_real_fix=real, is_inducing=inducing)).to_csv(p, index=False)
    return p


def test_wilson_matches_hand_value():
    # 8 of 10, z=1.96: centre (0.8 + .19208)/1.38416 = .7167, half .2265
    lo, hi = wilson(8, 10)
    assert lo == pytest.approx(0.4902, abs=5e-4) and hi == pytest.approx(0.9433, abs=5e-4)


def test_filled_audit(tmp_path, capsys):
    p = filled(tmp_path, ["y"] * 8 + ["n"] * 2, ["1"] * 5 + ["no"] * 5)
    t = audit(p).set_index(["repo", "question"])
    assert t.loc[("all", "is_real_fix"), "precision"] == 0.8
    assert t.loc[("all", "is_inducing"), "precision"] == 0.5
    assert main(["audit", str(p)]) == 0 and "is_real_fix" in capsys.readouterr().out


@pytest.mark.parametrize("bad", ["", "maybe"])
def test_refuses_blank_or_unknown_verdicts(tmp_path, capsys, bad):
    p = filled(tmp_path, ["y", "y"], ["n", bad])
    with pytest.raises(ValueError, match="1 of 2 rows"):
        audit(p)
    assert main(["audit", str(p)]) == 1
    out = capsys.readouterr()
    assert "refusing" in out.err and "precision" not in out.out
