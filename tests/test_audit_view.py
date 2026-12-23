import importlib.util
import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pandas as pd
import pytest
from test_szz import Repo

from bugrisk.audit import audit

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("audit_view", ROOT / "scripts" / "audit_view.py")
view = importlib.util.module_from_spec(spec)
spec.loader.exec_module(view)

EVIL = "</code><script>alert(1)</script><img src=x onerror=alert(2)>&amp;\"'"
COLUMNS = ["repo", "fix_sha", "fix_title", "fix_url", "inducing_sha", "inducing_url", "path", "is_real_fix",
           "is_inducing"]


class Page(HTMLParser):
    """What a browser would see: tags, attributes and the text of each diff line."""
    def __init__(self, text):
        super().__init__()
        self.tags, self.lines, self.in_code = [], [], False
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags.append((tag, a))
        if tag == "div" and "l" in a.get("class", "").split():
            self.lines.append([a["class"].split(), ""])
        self.in_code = tag == "code"

    def handle_endtag(self, tag):
        self.in_code = self.in_code and tag != "code"

    def handle_data(self, data):
        if self.in_code:
            self.lines[-1][1] += data

    @property
    def blamed(self):
        return [("+" if "add" in c else "-" if "del" in c else " ", t) for c, t in self.lines if "blamed" in c]


@pytest.fixture(scope="module")
def link(tmp_path_factory):
    """One link whose file was renamed between the two changes, with hostile text everywhere."""
    tmp_path = tmp_path_factory.mktemp("view")
    (tmp_path / "repos" / "scrapy").mkdir(parents=True)
    r = Repo(tmp_path / "repos" / "scrapy")
    body = "".join(f"def f{i}(x):\n    return x + {i}\n\n" for i in range(8))
    r.commit("init", old=body)
    bad = r.commit("add g", old="import os\n" + body + f"S = '''{EVIL}'''\nT = 1\n")
    r.git("mv", "old.py", "new.py")
    r.git("commit", "-q", "-m", "move")
    title = f"Fix, {EVIL}"
    fix = r.commit(title, new="import os\n" + body + "S = 0\nT = 1\n", other="NOTE = 'also changed'\n")
    url = "https://github.com/scrapy/scrapy/commit/"
    row = dict(zip(COLUMNS, ["scrapy", fix, title, url + fix, bad, url + bad, "new.py", "", ""], strict=True))
    return row, tmp_path / "repos"


@pytest.fixture
def made(link, tmp_path):
    row, repos = link
    csv = tmp_path / "audit.csv"
    pd.DataFrame([row]).to_csv(csv, index=False, lineterminator="\n")
    return csv, repos


def test_highlights_the_blamed_lines_on_both_sides(made):
    page = Page(view.build(*made))
    assert page.blamed == [("-", f"S = '''{EVIL}'''"), ("+", f"S = '''{EVIL}'''")]
    text = [t for _, t in page.lines]
    assert "NOTE = 'also changed'" in text  # the whole fix is shown, not only the audited file
    assert "import os" in text  # the inducing diff was found under the file's old name


def test_repo_content_cannot_become_markup(made):
    html = view.build(*made)
    tags = Page(html).tags
    assert [t for t, _ in tags].count("script") == 1 and "img" not in [t for t, _ in tags]
    assert not any(k.startswith("on") for _, a in tags for k in a)
    assert "<img" not in html and "alert(1)</script>" not in html
    csp = next(a["content"] for t, a in tags if a.get("http-equiv") == "Content-Security-Policy")
    assert "default-src 'none'" in csp and "unsafe" not in csp


def test_no_verdict_is_prefilled_or_suggested(made):
    html = view.build(*made)
    body = next(a for t, a in Page(html).tags if t == "body")
    assert json.loads(body["data-rows"])[0][-2:] == ["", ""]
    buttons = [a for t, a in Page(html).tags if t == "button" and "data-v" in a]
    assert [(b["data-q"], b["data-v"]) for b in buttons] == [("0", "y"), ("0", "n"), ("1", "y"), ("1", "n")]
    assert {b["aria-pressed"] for b in buttons} == {"false"} and len({b.get("class") for b in buttons}) == 1
    assert not re.search(r"\b(likely|probably|suggest\w*|recommend\w*|confidence)\b", view.PAGE + view.JS, re.I)


def test_verdicts_already_entered_by_the_human_survive(made):
    csv, repos = made
    df = pd.read_csv(csv, dtype=str, keep_default_na=False)
    df["is_real_fix"] = "No"
    df.to_csv(csv, index=False)
    body = next(a for t, a in Page(view.build(csv, repos)).tags if t == "body")
    assert json.loads(body["data-rows"])[0][-2:] == ["n", ""]


@pytest.mark.parametrize("column,value,message", [
    ("repo", "../elsewhere", "dev repo"), ("repo", "aiohttp", "dev repo"),
    ("fix_sha", "--output=x", "sha"), ("fix_url", "javascript:alert(1)", "URL"),
    ("is_inducing", "maybe", "verdict"), ("path", "other.py", "blame"),
])
def test_refuses_bad_rows(made, column, value, message):
    csv, repos = made
    df = pd.read_csv(csv, dtype=str, keep_default_na=False)
    df[column] = value
    df.to_csv(csv, index=False)
    with pytest.raises(ValueError, match=message):
        view.build(csv, repos)


def node(code):
    exe = shutil.which("node")
    if not exe:
        pytest.skip("node is not installed")
    out = subprocess.run([exe, "-"], input=view.CORE_JS + code, capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_keys():
    got = node("""
let s = {i: 0, q: 0, v: [["", ""], ["", ""]]}; const seen = [];
for (const k of ["x", "y", "N", "ArrowRight", "ArrowRight", "2", "y", "Backspace", "ArrowLeft", "ArrowLeft"]) {
  s = press(s, k) || s; seen.push([s.i, s.q, s.v.flat().join("|")]);
}
console.log(JSON.stringify(seen));""")
    assert got == [
        [0, 0, "|||"],       # other keys do nothing
        [0, 1, "y|||"],      # an answer moves on to the second question
        [0, 1, "y|n||"],     # and then stays, so a slip can be corrected
        [1, 0, "y|n||"], [1, 0, "y|n||"],  # arrows stop at the end
        [1, 1, "y|n||"], [1, 1, "y|n||y"], [1, 1, "y|n||"],
        [0, 0, "y|n||"], [0, 0, "y|n||"],
    ]


def test_export_is_the_same_csv_with_verdicts(tmp_path):
    src = ROOT / "reports" / "audit.csv"
    df = pd.read_csv(src, dtype=str, keep_default_na=False)
    df.loc[0, "fix_title"] = 'Fix "a", b\nand é'
    df[["is_real_fix", "is_inducing"]] = ""
    blank = [["", ""]] * len(df)
    made_up = [["y", "n"]] * len(df)  # fixture verdicts, only ever written to tmp_path
    args = f"{json.dumps(list(df.columns))}, {json.dumps(df.to_numpy().tolist())}"
    out = node(f"console.log(JSON.stringify([toCsv({args}, {json.dumps(blank)}), "
               f"toCsv({args}, {json.dumps(made_up)})]));")
    assert out[0] == df.to_csv(index=False, lineterminator="\n")
    p = tmp_path / "audit.csv"
    p.write_text(out[1], encoding="utf-8", newline="")
    t = audit(p).set_index(["repo", "question"]).hits
    assert t["all", "is_real_fix"] == len(df) and t["all", "is_inducing"] == 0
    p.write_text(out[0], encoding="utf-8", newline="")
    with pytest.raises(ValueError, match="blank"):
        audit(p)
