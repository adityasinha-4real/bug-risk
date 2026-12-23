"""Write reports/audit.html: a local page for judging the links in reports/audit.csv one at a time.

It shows the evidence and records what the human types. It never proposes a verdict.
Repo content is read through git only, HTML-escaped, and a hash-based CSP blocks any script but ours.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from base64 import b64encode
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from html import escape
from pathlib import Path

import pandas as pd

from bugrisk.audit import NO, QUESTIONS, YES
from bugrisk.gitio import EMPTY_TREE, Commit, git
from bugrisk.mining import DEV_REPOS
from bugrisk.szz import _ranges, code_lines, deleted_lines

ROOT = Path(__file__).resolve().parents[1]
_SHA = re.compile(r"[0-9a-f]{40}")
_HUNK = re.compile(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_BLAME = re.compile(r"([0-9a-f]{40}) (\d+) (\d+)")
# -w because SZZ ignores whitespace: the line numbers must come from the same diff.
DIFF = ("diff", "-w", "-M", "--no-color", "--no-ext-diff", "--no-textconv")

CSS = """
:root { color-scheme: light dark; --bg: #fff; --fg: #1c2024; --dim: #60646c; --line: #d9dce1; --bar: #f5f6f8;
  --add: #e6f6ea; --del: #fdebec; --mark: #ffe28a; --edge: #a86500; --focus: #2457c5; }
@media (prefers-color-scheme: dark) { :root { --bg: #15171a; --fg: #e4e6e9; --dim: #a0a5ad; --line: #363a40;
  --bar: #1d2024; --add: #14301d; --del: #3a1b1e; --mark: #5e4700; --edge: #f0b429; --focus: #8fb0ff; } }
* { box-sizing: border-box; }
[hidden] { display: none !important; }
body { margin: 0; height: 100vh; display: flex; flex-direction: column; background: var(--bg); color: var(--fg);
  font: 15px/1.45 system-ui, sans-serif; }
header, footer { background: var(--bar); padding: 10px 16px; display: flex; flex-wrap: wrap; gap: 8px 24px;
  align-items: center; }
header { border-bottom: 1px solid var(--line); }
footer { border-top: 1px solid var(--line); }
header > :last-child, footer > :last-child { margin-left: auto; }
main { flex: 1; min-height: 0; }
.link { height: 100%; display: flex; flex-direction: column; }
h1 { font-size: 18px; margin: 12px 16px; overflow-wrap: anywhere; }
h2 { font-size: 14px; margin: 0; padding: 8px 16px; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
h3 { font: 600 13px ui-monospace, Consolas, monospace; margin: 0; padding: 8px 16px; background: var(--bar);
  overflow-wrap: anywhere; }
.panes { flex: 1; min-height: 0; display: grid; grid-template-columns: 1fr 1fr; border-top: 1px solid var(--line); }
.pane { min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.pane + .pane { border-left: 1px solid var(--line); }
.diff { flex: 1; overflow: auto; position: relative; }
.l { display: grid; grid-template-columns: 5ch 5ch 2ch 1fr; font: 13px/1.5 ui-monospace, Consolas, monospace;
  border-left: 5px solid transparent; }
.l span { color: var(--dim); text-align: right; user-select: none; }
.l code { font: inherit; white-space: pre-wrap; overflow-wrap: anywhere; tab-size: 4; }
.l b { font-weight: 400; text-align: center; user-select: none; }
.add { background: var(--add); } .del { background: var(--del); }
.blamed { background: var(--mark); border-left-color: var(--edge); }
.gap, .note { color: var(--dim); padding: 4px 16px; font-size: 13px; margin: 0; }
.gap { font-family: ui-monospace, Consolas, monospace; border-top: 1px solid var(--line); }
a { color: var(--focus); }
button { font: inherit; padding: 4px 12px; border: 1px solid var(--dim); border-radius: 4px; background: var(--bg);
  color: var(--fg); cursor: pointer; }
button[aria-pressed=true] { background: var(--fg); color: var(--bg); }
button:focus-visible, a:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }
.q { padding: 4px 8px; border: 2px solid transparent; border-radius: 6px; }
.q.active { border-color: var(--focus); }
.help { color: var(--dim); font-size: 13px; }
@media (max-width: 900px) { .panes { grid-template-columns: 1fr; grid-template-rows: 1fr 1fr; }
  .pane + .pane { border-left: 0; border-top: 1px solid var(--line); } }
"""

# Pure functions, tested with node.
CORE_JS = """
"use strict";
const QUESTIONS = ["is_real_fix", "is_inducing"];
function toCsv(columns, rows, verdicts) {
  const cell = s => /[",\\r\\n]/.test(s) ? '"' + s.replaceAll('"', '""') + '"' : s;
  const at = QUESTIONS.map(q => columns.indexOf(q));
  const filled = rows.map((r, i) => r.map((c, j) => at.includes(j) ? verdicts[i][at.indexOf(j)] : c));
  return [columns, ...filled].map(r => r.map(cell).join(",") + "\\n").join("");
}
function goTo(s, i) {
  i = Math.max(0, Math.min(s.v.length - 1, i));
  return i === s.i ? s : {...s, i, q: s.v[i][0] && !s.v[i][1] ? 1 : 0};
}
function answer(s, q, value) {
  const v = s.v.map(p => [...p]);
  v[s.i][q] = value;
  return {...s, v, q: value ? 1 : q};
}
function press(s, key) {
  if (key === "ArrowRight") return goTo(s, s.i + 1);
  if (key === "ArrowLeft") return goTo(s, s.i - 1);
  if (key === "1" || key === "2") return {...s, q: Number(key) - 1};
  if (key === "Backspace") return answer(s, s.q, "");
  key = key.toLowerCase();
  return key === "y" || key === "n" ? answer(s, s.q, key) : null;
}
"""

UI_JS = """
const $ = id => document.getElementById(id);
const {columns, rows, store} = Object.fromEntries(
  Object.entries(document.body.dataset).map(([k, v]) => [k, JSON.parse(v)]));
const links = [...document.querySelectorAll(".link")];
let state = {i: 0, q: 0, v: rows.map(r => QUESTIONS.map(q => r[columns.indexOf(q)]))};
let shown = -1;
try {
  const old = JSON.parse(localStorage.getItem(store));
  if (old && old.v.length === rows.length) state = old;
} catch { /* nothing saved, or storage is off: save() reports the latter */ }

function save() {
  try { localStorage.setItem(store, JSON.stringify(state)); $("saved").textContent = ""; }
  catch { $("saved").textContent = "This browser is not saving your answers. Export before you close the page."; }
}
function draw() {
  if (shown !== state.i) {
    links.forEach((x, i) => { x.hidden = i !== state.i; });
    for (const d of links[state.i].querySelectorAll(".diff")) {
      const first = d.querySelector(".blamed");
      d.scrollTop = first ? first.offsetTop - d.clientHeight / 3 : 0;
    }
    shown = state.i;
  }
  const done = state.v.filter(p => p[0] && p[1]).length;
  $("progress").textContent = `Link ${state.i + 1} of ${rows.length}. ${done} of ${rows.length} answered.`;
  document.querySelectorAll(".q").forEach((x, q) => x.classList.toggle("active", q === state.q));
  document.querySelectorAll("[data-v]").forEach(b =>
    b.setAttribute("aria-pressed", String(state.v[state.i][b.dataset.q] === b.dataset.v)));
}
function set(next) { state = next; save(); draw(); }

document.addEventListener("keydown", e => {
  // Holding y must not answer both questions.
  if (e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
  const next = press(state, e.key);
  if (next) { e.preventDefault(); set(next); }
});
document.querySelectorAll("[data-v]").forEach(b =>
  b.addEventListener("click", () => set(answer(state, Number(b.dataset.q), b.dataset.v))));
$("prev").addEventListener("click", () => set(goTo(state, state.i - 1)));
$("next").addEventListener("click", () => set(goTo(state, state.i + 1)));
$("export").addEventListener("click", () => {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([toCsv(columns, rows, state.v)], {type: "text/csv"}));
  a.download = "audit.csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  const blank = state.v.flat().filter(x => !x).length;
  $("status").textContent = blank ? `Exported with ${blank} blank answers. bugrisk audit needs all of them.`
                                  : "Exported.";
});
save();
draw();
"""
JS = CORE_JS + UI_JS

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Label audit</title>
<style>{css}</style>
</head>
<body data-columns="{columns}" data-rows="{rows}" data-store="{store}">
<header>
<strong id="progress" aria-live="polite"></strong>
<span><button id="prev">&larr; Previous</button> <button id="next">Next &rarr;</button></span>
<span id="saved" role="alert"></span>
<span><span id="status" role="status"></span> <button id="export">Export CSV</button></span>
</header>
<main>
{links}
</main>
<footer>
<div class="q">1. Is the first change a real bug fix? (is_real_fix) {buttons0}</div>
<div class="q">2. Did the second change introduce that bug? (is_inducing) {buttons1}</div>
<span class="help">y / n answer, 1 / 2 pick a question, Backspace clears, &larr; / &rarr; change link</span>
</footer>
<script>{js}</script>
</body>
</html>
"""


def load(sha: str, repo: str) -> Commit:
    parents = git(repo, "log", "-1", "--format=%P", sha).split()
    return Commit(sha, (parents or [EMPTY_TREE])[0], "", 0, "")


def blamed_lines(repo: str, fix: Commit, inducing_sha: str, path: str) -> tuple[set[int], dict[str, set[int]]]:
    """The lines behind one link: numbers in `path` before the fix, and {name then: numbers} in the inducing change.

    Same line selection and blame flags as szz.py, but keeping where each line stood in the inducing change.
    """
    nums = deleted_lines(repo, fix).get(path, [])
    keep = code_lines(git(repo, "show", f"{fix.parent}:{path}")) if nums else set()
    before: set[int] = set()
    then: dict[str, set[int]] = defaultdict(set)
    if nums := [n for n in nums if n in keep]:
        raw = git(repo, "blame", "--first-parent", "-w", "-M", "--line-porcelain",
                  *(f"-L{a},{b}" for a, b in _ranges(nums)), fix.parent, "--", path)
        sha, orig = "", 0
        for line in raw.split("\n"):
            if m := _BLAME.match(line):
                sha, orig = m[1], int(m[2])
                if sha == inducing_sha:
                    before.add(int(m[3]))
            elif line.startswith("filename ") and sha == inducing_sha:
                then[line[9:]].add(orig)
    if not before:
        raise ValueError(f"blame of {path} before {fix.sha[:12]} does not reach {inducing_sha[:12]}")
    return before, dict(then)


def changed_files(repo: str, c: Commit) -> list[tuple[str, str]]:
    """(old path, new path) for every file in the change."""
    parts = iter(git(repo, *DIFF, "--name-status", "-z", c.parent, c.sha).split("\0"))
    out = []
    for status in parts:
        if status:
            old = next(parts)
            out.append((old, next(parts) if status[0] in "RC" else old))
    return out


def file_diff(repo: str, c: Commit, old: str, new: str, old_marks=frozenset(), new_marks=frozenset()) -> str:
    """One file's diff as escaped HTML. Marks are the line numbers to highlight on either side."""
    raw = git(repo, "--literal-pathspecs", *DIFF, "-U5", c.parent, c.sha, "--", *dict.fromkeys((old, new)))
    name = old if old == new else f"{old} → {new}"
    out, a, b, in_hunk = [f"<h3>{escape(name)}</h3>"], 0, 0, False
    missing_old, missing_new = set(old_marks), set(new_marks)
    for line in raw.removesuffix("\n").split("\n"):
        if m := _HUNK.match(line):
            a, b, in_hunk = int(m[1]), int(m[2]), True
            out.append(f'<p class="gap">{escape(line)}</p>')
        elif in_hunk and line.startswith("\\"):
            out.append(f'<p class="note">{escape(line[2:])}</p>')
        elif in_hunk:
            sign, text = line[:1] or " ", line[1:]
            on_old, on_new = sign != "+", sign != "-"
            marked = (on_old and a in old_marks) or (on_new and b in new_marks)
            missing_old.discard(a if on_old else None)
            missing_new.discard(b if on_new else None)
            kind = {"+": " add", "-": " del"}.get(sign, "") + (" blamed" if marked else "")
            out.append(f'<div class="l{kind}"><span>{a if on_old else ""}</span><span>{b if on_new else ""}</span>'
                       f"<b>{sign}</b><code>{escape(text)}</code></div>")
            a, b = a + on_old, b + on_new
    if not in_hunk:
        out.append('<p class="note">No text changes to show (whitespace only, binary, empty or renamed).</p>')
    if missing := sorted(missing_old | missing_new):
        out.append(f'<p class="note">Blamed lines outside this diff: {", ".join(map(str, missing))}</p>')
    return "\n".join(out)


def check(row: dict[str, str]) -> None:
    if row["repo"] not in DEV_REPOS:
        raise ValueError(f"not a dev repo: {row['repo']!r}")
    for k in ("fix_sha", "inducing_sha"):
        if not _SHA.fullmatch(row[k]):
            raise ValueError(f"{k} is not a full sha: {row[k]!r}")
    for k in ("fix_url", "inducing_url"):
        if not row[k].startswith("https://github.com/"):
            raise ValueError(f"{k} is not a GitHub URL: {row[k]!r}")


def link_html(row: dict[str, str], repos: Path) -> str:
    repo = str(repos / row["repo"])
    fix, inducing = load(row["fix_sha"], repo), load(row["inducing_sha"], repo)
    before, then = blamed_lines(repo, fix, inducing.sha, row["path"])
    files = sorted(changed_files(repo, fix), key=lambda f: f[0] != row["path"])  # audited file first
    first = "\n".join(file_diff(repo, fix, o, n, old_marks=before if o == row["path"] else frozenset())
                      for o, n in files)
    olds = {n: o for o, n in changed_files(repo, inducing)}
    second = "\n".join(file_diff(repo, inducing, olds.get(n, n), n, new_marks=marks) for n, marks in then.items())

    def pane(heading: str, k: str, diff: str) -> str:
        return (f'<div class="pane"><h2>{heading} <a href="{escape(row[k + "_url"])}" target="_blank" '
                f'rel="noreferrer">{escape(row[k + "_sha"][:12])}</a></h2><div class="diff" tabindex="0">'
                f"{diff}</div></div>")

    return (f'<section class="link" hidden><h1>{escape(row["repo"])}: {escape(row["fix_title"])}</h1>'
            f'<p class="note">Audited file: {escape(row["path"])}. Highlighted lines are the ones git blame '
            f'connects. Whitespace changes are hidden.</p><div class="panes">'
            f'{pane("1. Change labelled as a fix, all files", "fix", first)}'
            f'{pane("2. Change that blame points to, same file", "inducing", second)}</div></section>')


def _verdict(value: str) -> str:
    v = value.strip().lower()
    if v and v not in YES | NO:
        raise ValueError(f"unreadable verdict: {value!r} (use y or n)")
    return "y" if v in YES else "n" if v in NO else ""


def build(csv: str | Path, repos: str | Path) -> str:
    df = pd.read_csv(csv, dtype=str, keep_default_na=False)
    for q in QUESTIONS:
        df[q] = df[q].map(_verdict)  # what the human already entered, or blank
    records = df.to_dict("records")
    for r in records:
        check(r)
    with ThreadPoolExecutor(8) as pool:
        links = list(pool.map(lambda r: link_html(r, Path(repos)), records))
    rows = json.dumps(df.to_numpy().tolist())
    # Answers are saved per CSV content, so a new sample or an edited CSV never picks up old ones.
    store = "bugrisk-audit-" + hashlib.sha256(rows.encode()).hexdigest()[:16]

    def digest(text: str) -> str:
        return f"'sha256-{b64encode(hashlib.sha256(text.encode()).digest()).decode()}'"

    def buttons(q: int) -> str:
        return " ".join(f'<button data-q="{q}" data-v="{v}" aria-pressed="false" aria-label="{QUESTIONS[q]}: {word}">'
                        f"{word}</button>" for v, word in (("y", "Yes"), ("n", "No")))

    return PAGE.format(
        csp=f"default-src 'none'; script-src {digest(JS)}; style-src {digest(CSS)}; "
            "base-uri 'none'; form-action 'none'",
        css=CSS, js=JS, columns=escape(json.dumps(list(df.columns))), rows=escape(rows),
        store=escape(json.dumps(store)), links="\n".join(links), buttons0=buttons(0), buttons1=buttons(1))


def main() -> int:
    out = ROOT / "reports" / "audit.html"
    try:
        html = build(ROOT / "reports" / "audit.csv", ROOT / "repos")
    except (OSError, ValueError, RuntimeError) as e:
        print(f"no page written: {e}", file=sys.stderr)
        return 1
    out.write_text(html, encoding="utf-8", newline="\n")
    print(f"{out}: {html.count('<section')} links, {len(html) / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
