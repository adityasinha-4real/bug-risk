"""The three GitHub calls the App makes. Permissions: contents read, pull requests write."""
from __future__ import annotations

import time

import httpx
import jwt

MARKER = "<!-- bugrisk -->"


class GitHub:
    def __init__(self, app_id: str | int, private_key: str, api: str = "https://api.github.com",
                 transport: httpx.BaseTransport | None = None):
        self.app_id, self.key = str(app_id), private_key
        self.http = httpx.Client(base_url=api, transport=transport, timeout=30, headers={
            "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "bugrisk"})

    def _call(self, method: str, url: str, token: str, **kw) -> httpx.Response:
        r = self.http.request(method, url, headers={"Authorization": f"Bearer {token}"}, **kw)
        r.raise_for_status()
        return r

    def token(self, installation: int, repo: str) -> str:
        """A one-hour token for this repo only."""
        now = int(time.time())
        app = jwt.encode(dict(iat=now - 60, exp=now + 540, iss=self.app_id), self.key, algorithm="RS256")
        return self._call("POST", f"/app/installations/{installation}/access_tokens", app, json=dict(
            repositories=[repo.split("/")[1]],
            permissions=dict(contents="read", pull_requests="write"))).json()["token"]

    def find_comment(self, token: str, repo: str, number: int) -> int | None:
        """Our own comment. Anyone can paste the marker, so the comment must also come from this App."""
        page = 1
        while True:
            batch = self._call("GET", f"/repos/{repo}/issues/{number}/comments", token,
                               params=dict(per_page=100, page=page)).json()
            for c in batch:
                by = (c.get("performed_via_github_app") or {}).get("id")
                if str(by) == self.app_id and MARKER in (c.get("body") or ""):
                    return c["id"]
            if len(batch) < 100:
                return None
            page += 1

    def upsert_comment(self, token: str, repo: str, number: int, body: str | None) -> None:
        """body=None: nothing to say, so do not start a thread, but do correct an earlier comment."""
        found = self.find_comment(token, repo, number)
        text = f"{MARKER}\n{body or 'This version of the PR changes no production Python, so it has no score.'}"
        if found:
            self._call("PATCH", f"/repos/{repo}/issues/comments/{found}", token, json=dict(body=text))
        elif body:
            self._call("POST", f"/repos/{repo}/issues/{number}/comments", token, json=dict(body=text))
