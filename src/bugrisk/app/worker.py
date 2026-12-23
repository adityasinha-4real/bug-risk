"""Takes jobs from the queue: fetch into a bare clone, score, comment. PR code is never checked out or run."""
from __future__ import annotations

import base64
import json
import logging
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from ..experiments import STATUS
from ..features import in_population
from ..gitio import git
from ..history import pr_change
from ..models import RepoData
from ..score import ROOT, Profile, Score, TooLittleHistory, build_profile, dev_pool, score_pr
from .github import GitHub
from .queue import Queue

log = logging.getLogger("bugrisk")
REFIT_SECONDS = 7 * 86_400


def github_url(repo: str) -> str:
    return f"https://github.com/{repo}.git"


def fetch(cache: Path, url: str, repo: str, base: str, number: int, token: str | None) -> tuple[str, str, str]:
    """(bare clone, base sha, head sha). The token goes through the environment, so it reaches neither the
    command line nor the clone's config file. A bare repo has no working tree, so nothing is checked out."""
    dest = cache / f"{repo}.git"
    if not (dest / "HEAD").exists():
        dest.mkdir(parents=True, exist_ok=True)
        git(str(dest), "init", "-q", "--bare")
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env |= {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
                "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"}
    # '+' accepts a force-push. The PR ref lives in the base repo, so forks need no extra access.
    out = subprocess.run(["git", "-C", str(dest), "fetch", "-q", "--no-tags", "--no-recurse-submodules", url,
                          f"+refs/heads/{base}:refs/heads/{base}", f"+refs/pull/{number}/head:refs/pull/{number}/head"],
                         env=env, capture_output=True)
    if out.returncode:
        raise RuntimeError(f"git fetch: {out.stderr.decode(errors='replace')[:300]}")
    return (str(dest), git(str(dest), "rev-parse", f"refs/heads/{base}").strip(),
            git(str(dest), "rev-parse", f"refs/pull/{number}/head").strip())


def holdout_line(root: Path = ROOT) -> str:
    """The measured precision, once a human has run Phase 4 and saved it. Until then, the status."""
    path = root / "reports" / "holdout.json"
    if not path.exists():
        return f"Precision: {STATUS}."
    h = json.loads(path.read_text(encoding="utf-8"))
    return f"On holdout repos, {h['p']:.0%} of the top 10% needed a later fix (base rate {h['base']:.0%})."


def comment(s: Score) -> str:
    why = "\n".join(f"- {r}" for r in s.reasons) or "- nothing stands out"
    return (f"**Bug risk: higher than {s.percentile}% of the last {s.compared_with} changes landed in this repo**\n\n"
            f"What raises the score:\n{why}\n\n"
            f"This ranks PRs for review effort. It does not say that this PR has a bug.\n"
            f"{holdout_line()}\n\n<sub>Scored at {s.head[:10]}</sub>")


def no_score(reason: str) -> str:
    return f"**Bug risk: no score.** This repo has too little history: {reason}.\n{holdout_line()}"


class Worker:
    def __init__(self, queue: Queue, github: GitHub, cache: Path, url: Callable[[str], str] = github_url,
                 others: Callable[[], list[RepoData]] = dev_pool):
        self.queue, self.github, self.cache, self.url, self.others = queue, github, Path(cache), url, others
        self.profiles: dict[tuple[str, str], tuple[float, Profile]] = {}

    def profile(self, path: str, repo: str, base: str, sha: str) -> Profile:
        at, p = self.profiles.get((repo, base), (0.0, None))
        if p is None or time.time() - at > REFIT_SECONDS:
            p = build_profile(path, sha, self.others())
            self.profiles[repo, base] = (time.time(), p)
        return p

    def handle(self, job: dict) -> None:
        repo, number = job["repo"], job["number"]
        token = self.github.token(job["installation"], repo)
        path, base, head = fetch(self.cache, self.url(repo), repo, job["base"], number, token)
        try:
            body = None
            if in_population(pr_change(path, base, head)):  # check first: fitting a profile takes minutes
                s = score_pr(path, base, head, self.profile(path, repo, job["base"], base))
                body = comment(s) if s else None
        except TooLittleHistory as e:
            body = no_score(str(e))
        # Scoring can take minutes, and installation tokens last an hour: ask for a fresh one.
        self.github.upsert_comment(self.github.token(job["installation"], repo), repo, number, body)

    def step(self) -> bool:
        """Run one job. False if there was none."""
        claimed = self.queue.claim()
        if claimed is None:
            return False
        job, version = claimed
        try:
            self.handle(job)
            self.queue.finish(job, version)
        except Exception as e:  # one bad repo must not stop the worker
            log.exception("%s#%s failed", job["repo"], job["number"])
            self.queue.finish(job, version, f"{type(e).__name__}: {e}"[:500])
        return True

    def run(self) -> None:
        while True:
            if not self.step():
                time.sleep(2)
