"""A small durable queue in SQLite. It also remembers delivery IDs, so a redelivered webhook does no work twice."""
from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MAX_ATTEMPTS = 3
STALE_SECONDS = 3600  # a job claimed this long ago belonged to a worker that died

_SCHEMA = """
CREATE TABLE IF NOT EXISTS deliveries (id TEXT PRIMARY KEY, seen_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (
  repo TEXT NOT NULL, number INTEGER NOT NULL, job TEXT NOT NULL, version INTEGER NOT NULL,
  state TEXT NOT NULL, attempts INTEGER NOT NULL, changed_at REAL NOT NULL, error TEXT,
  PRIMARY KEY (repo, number));
"""


class Queue:
    def __init__(self, path: str | Path):
        self.path = str(path)
        with self._db() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            if db.in_transaction:
                db.execute("COMMIT")
        finally:
            db.close()  # an open transaction is rolled back

    def push(self, delivery: str, job: dict | None) -> bool:
        """Record the delivery and its job together. False if the delivery was seen before.
        There is one row per PR, so a force-push replaces a job that has not run yet."""
        with self._db() as db:
            if not db.execute("INSERT OR IGNORE INTO deliveries VALUES (?, ?)", (delivery, time.time())).rowcount:
                return False
            if job:
                db.execute(
                    "INSERT INTO jobs VALUES (?, ?, ?, 1, 'waiting', 0, ?, NULL) ON CONFLICT (repo, number) DO UPDATE "
                    "SET job = excluded.job, version = version + 1, state = 'waiting', attempts = 0, "
                    "changed_at = excluded.changed_at, error = NULL",
                    (job["repo"], job["number"], json.dumps(job), time.time()))
            return True

    def claim(self) -> tuple[dict, int] | None:
        with self._db() as db:
            row = db.execute(
                "SELECT repo, number, job, version FROM jobs WHERE attempts < ? AND "
                "(state = 'waiting' OR (state = 'running' AND changed_at < ?)) ORDER BY changed_at LIMIT 1",
                (MAX_ATTEMPTS, time.time() - STALE_SECONDS)).fetchone()
            if row is None:
                return None
            db.execute("UPDATE jobs SET state = 'running', attempts = attempts + 1, changed_at = ? "
                       "WHERE repo = ? AND number = ?", (time.time(), row[0], row[1]))
            return json.loads(row[2]), row[3]

    def finish(self, job: dict, version: int, error: str | None = None) -> None:
        """Does nothing if a newer push replaced the job meanwhile: that one still has to run."""
        with self._db() as db:
            db.execute(
                "UPDATE jobs SET error = ?, changed_at = ?, state = CASE WHEN ? IS NULL THEN 'done' "
                "WHEN attempts >= ? THEN 'failed' ELSE 'waiting' END WHERE repo = ? AND number = ? AND version = ?",
                (error, time.time(), error, MAX_ATTEMPTS, job["repo"], job["number"], version))

    def states(self) -> dict[tuple[str, int], str]:
        with self._db() as db:
            return {(r, n): s for r, n, s in db.execute("SELECT repo, number, state FROM jobs")}
