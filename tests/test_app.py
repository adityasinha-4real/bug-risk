"""The App, offline: signed payloads from tests/payloads, a fake GitHub API, and local repos as remotes."""
import hashlib
import hmac
import json
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from test_score import history, other

from bugrisk.app import worker as worker_module
from bugrisk.app.github import MARKER, GitHub
from bugrisk.app.queue import MAX_ATTEMPTS, Queue
from bugrisk.app.webhook import create_app, to_job
from bugrisk.app.worker import Worker, holdout_line
from bugrisk.gitio import git

SECRET = "s3cret"
APP_ID = 77


def payload(name):
    return (Path(__file__).parent / "payloads" / f"{name}.json").read_bytes()


def job(name):
    return to_job(json.loads(payload(name)))


@pytest.fixture
def queue(tmp_path):
    return Queue(tmp_path / "q.sqlite")


@pytest.fixture
def send(queue):
    client = TestClient(create_app(SECRET, queue))

    def post(body, delivery="d1", event="pull_request", secret=SECRET, **headers):
        sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return client.post("/webhook", content=body, headers={
            "X-Hub-Signature-256": sig, "X-GitHub-Delivery": delivery, "X-GitHub-Event": event, **headers})
    return post


def test_valid_delivery_is_queued(send, queue):
    assert send(payload("opened")).status_code == 202
    assert queue.claim()[0] == dict(repo="acme/shop", number=7, base="main", head="1" * 40, installation=9009)


@pytest.mark.parametrize("header", [None, "", "sha256=", "sha256=" + "0" * 64, "sha1=abc", "ünsafe".encode()])
def test_bad_signature_is_refused(send, queue, header):
    assert send(payload("opened"), secret="wrong").status_code == 401
    client = TestClient(create_app(SECRET, queue))
    h = {"X-GitHub-Delivery": "d", "X-GitHub-Event": "pull_request"}
    if header is not None:
        h["X-Hub-Signature-256"] = header
    assert client.post("/webhook", content=payload("opened"), headers=h).status_code == 401
    assert queue.claim() is None


def test_signature_is_compared_in_constant_time(send, monkeypatch):
    calls, real = [], hmac.compare_digest
    monkeypatch.setattr("bugrisk.app.webhook.hmac.compare_digest", lambda a, b: calls.append(1) or real(a, b))
    send(payload("opened"))
    assert calls == [1]


def test_empty_secret_is_refused(queue):
    with pytest.raises(ValueError):
        create_app("", queue)


def test_duplicate_delivery_runs_once(send, queue):
    assert send(payload("opened"), "same").status_code == 202
    done, version = queue.claim()
    queue.finish(done, version)
    again = send(payload("opened"), "same")
    assert (again.status_code, again.text) == (200, "duplicate") and queue.claim() is None


def test_force_push_replaces_the_waiting_job(send, queue):
    send(payload("opened"), "d1")
    send(payload("force_push"), "d2")
    assert queue.claim()[0]["head"] == "2" * 40 and queue.claim() is None


def test_force_push_during_a_run_is_not_lost(send, queue):
    send(payload("opened"), "d1")
    old, version = queue.claim()
    send(payload("force_push"), "d2")
    queue.finish(old, version)  # the old run ends after the push
    assert queue.claim()[0]["head"] == "2" * 40


def test_other_events_and_malformed_payloads(send, queue):
    assert send(b"{}", event="ping").status_code == 200
    assert send(payload("closed")).text == "ignored"
    assert send(b"not json").status_code == 400
    for path, value in [("full_name", "../../etc/x"), ("full_name", "a/.."), ("full_name", "--upload-pack=x/y")]:
        d = json.loads(payload("opened"))
        d["repository"][path] = value
        assert send(json.dumps(d).encode()).status_code == 400
    assert queue.claim() is None


def test_failed_job_is_retried_then_given_up(queue):
    queue.push("d", job("opened"))
    for _ in range(MAX_ATTEMPTS):
        queue.finish(*queue.claim(), "boom")
    assert queue.claim() is None and queue.states() == {("acme/shop", 7): "failed"}


# ---- worker ----

class FakeGitHub:
    """Records every request. Comments behave like the real API."""

    def __init__(self, comments=()):
        self.comments, self.requests = list(comments), []

    def __call__(self, request):
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, request.url.path, body))
        if request.url.path.endswith("/access_tokens"):
            return httpx.Response(201, json=dict(token="t0ken"))
        if request.method == "GET":
            page = int(request.url.params["page"])
            return httpx.Response(200, json=self.comments[100 * (page - 1):100 * page])
        if request.method == "PATCH":
            c = next(c for c in self.comments if c["id"] == int(request.url.path.rsplit("/", 1)[1]))
            c["body"] = body["body"]
            return httpx.Response(200, json=c)
        self.comments.append(dict(id=1000 + len(self.comments), body=body["body"],
                                  performed_via_github_app=dict(id=APP_ID)))
        return httpx.Response(201, json=self.comments[-1])

    @property
    def ours(self):
        return [c["body"] for c in self.comments if (c["performed_via_github_app"] or {}).get("id") == APP_ID]


@pytest.fixture(scope="module")
def key():
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                           serialization.NoEncryption()).decode()


def set_pr(remote, sha):
    git(str(remote.path), "update-ref", "refs/pull/7/head", sha)


def make_worker(tmp_path, queue, key, remote, fake):
    # refs/pull/N/head lives in the base repo, for forks too
    git(str(remote.path), "update-ref", "refs/heads/main", remote.sha[remote.base])
    return Worker(queue, GitHub(APP_ID, key, transport=httpx.MockTransport(fake)), tmp_path / "clones",
                  url=lambda repo: str(remote.path), others=lambda: [other()])


@pytest.fixture(scope="module")
def big(tmp_path_factory):
    return history(tmp_path_factory.mktemp("big") / "r")


def test_fork_pr_then_force_push_keeps_one_comment(tmp_path, queue, key, big):
    fake = FakeGitHub([dict(id=i, body="hi", performed_via_github_app=None) for i in range(100)]
                      + [dict(id=500, body=f"{MARKER} pasted by a user", performed_via_github_app=None)])
    w = make_worker(tmp_path, queue, key, big, fake)
    set_pr(big, big.sha[big.pr])
    queue.push("d1", job("fork_opened"))
    assert w.step() and queue.states() == {("acme/shop", 7): "done"}
    [first] = fake.ours
    assert first.startswith(MARKER) and "% of the last 260 changes" in first and big.sha[big.pr][:10] in first
    assert "labels not yet audited, holdout pending" in first and first.count("\n- ") in (1, 2, 3)
    assert fake.requests[0][2]["permissions"] == dict(contents="read", pull_requests="write")

    set_pr(big, big.sha[big.docs])  # force-push: a different line of history, and no production code
    queue.push("d2", job("force_push"))
    assert w.step()
    [second] = fake.ours
    assert "no production Python" in second and fake.comments[100]["body"].endswith("pasted by a user")
    clone = tmp_path / "clones" / "acme" / "shop.git"
    assert git(str(clone), "rev-parse", "--is-bare-repository").strip() == "true"
    assert not list(clone.rglob("*.py")) and "t0ken" not in (clone / "config").read_text()


def test_docs_only_pr_gets_no_comment(tmp_path, queue, key, big):
    fake = FakeGitHub()
    w = make_worker(tmp_path, queue, key, big, fake)
    set_pr(big, big.sha[big.docs])
    queue.push("d1", job("opened"))
    assert w.step() and fake.comments == [] and queue.states() == {("acme/shop", 7): "done"}


def test_too_little_history_says_so(tmp_path, queue, key):
    small = history(tmp_path / "small", n=30)
    fake = FakeGitHub()
    w = make_worker(tmp_path, queue, key, small, fake)
    set_pr(small, small.sha[small.pr])
    queue.push("d1", job("opened"))
    w.step()
    [text] = fake.ours
    assert "no score" in text and "30 production changes have landed, 200 are needed" in text and "%" not in text


def test_worker_survives_a_broken_repo(tmp_path, queue, key, big):
    w = make_worker(tmp_path, queue, key, big, FakeGitHub())
    w.url = lambda repo: str(tmp_path / "missing")
    queue.push("d1", job("opened"))
    assert w.step() and queue.states() == {("acme/shop", 7): "waiting"}


def test_token_is_passed_by_environment_only(tmp_path, monkeypatch):
    seen = {}

    def fake_run(args, env, **kw):
        seen.update(args=args, env=env)
        raise RuntimeError("stop")
    monkeypatch.setattr(worker_module.subprocess, "run", fake_run)
    monkeypatch.setattr(worker_module, "git", lambda *a: "")
    with pytest.raises(RuntimeError, match="stop"):
        worker_module.fetch(tmp_path, "https://github.com/a/b.git", "a/b", "main", 1, "t0ken")
    assert "t0ken" not in " ".join(seen["args"]) and seen["env"]["GIT_CONFIG_COUNT"] == "1"
    assert seen["env"]["GIT_TERMINAL_PROMPT"] == "0"


def test_holdout_line_is_read_not_typed(tmp_path):
    assert "holdout pending" in holdout_line(tmp_path)
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "holdout.json").write_text('{"p": 0.21, "base": 0.05}')
    assert holdout_line(tmp_path) == "On holdout repos, 21% of the top 10% needed a later fix (base rate 5%)."
