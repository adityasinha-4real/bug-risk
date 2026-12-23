"""GitHub webhook receiver. It checks, stores and answers. All real work happens in worker.py."""
from __future__ import annotations

import hashlib
import hmac
import json
import re

from fastapi import FastAPI, Request, Response
from starlette.concurrency import run_in_threadpool

from .queue import Queue

ACTIONS = {"opened", "synchronize", "reopened", "ready_for_review"}
MAX_BODY = 25 * 1024 * 1024  # GitHub's own limit
# These end up in paths and URLs, so accept only what GitHub allows.
_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/(?!\.{1,2}$)[A-Za-z0-9._-]+")
_SHA = re.compile(r"[0-9a-f]{40}")


def signature_ok(secret: bytes, body: bytes, header: str | None) -> bool:
    want = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want.encode(), (header or "").encode("utf-8", "replace"))


def to_job(payload: dict) -> dict:
    """The few fields the worker needs. Raises if one is missing or malformed."""
    pr = payload["pull_request"]
    job = dict(repo=payload["repository"]["full_name"], number=pr["number"], base=pr["base"]["ref"],
               head=pr["head"]["sha"], installation=payload["installation"]["id"])
    if not (_REPO.fullmatch(job["repo"]) and _SHA.fullmatch(job["head"]) and isinstance(job["base"], str)
            and type(job["number"]) is int and type(job["installation"]) is int):
        raise ValueError("malformed field")
    return job


async def _body(request: Request) -> bytes | None:
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BODY:
            return None
    return bytes(data)


def create_app(secret: str, queue: Queue) -> FastAPI:
    if not secret:
        raise ValueError("a webhook secret is required")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.post("/webhook")
    async def webhook(request: Request) -> Response:
        body = await _body(request)
        if body is None:
            return Response("too large", 413)
        if not signature_ok(secret.encode(), body, request.headers.get("x-hub-signature-256")):
            return Response("bad signature", 401)
        delivery = request.headers.get("x-github-delivery")
        if not delivery:
            return Response("no delivery id", 400)
        if request.headers.get("x-github-event") != "pull_request":
            return Response("ignored", 200)
        try:
            payload = json.loads(body)
            job = to_job(payload) if payload["action"] in ACTIONS else None
        except (ValueError, KeyError, TypeError):
            return Response("malformed payload", 400)
        if job is None:
            return Response("ignored", 200)
        fresh = await run_in_threadpool(queue.push, delivery, job)
        return Response("queued", 202) if fresh else Response("duplicate", 200)

    return app
