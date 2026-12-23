"""Cyclomatic complexity of file contents. The code is parsed, never imported or run."""
from __future__ import annotations

import ast
import subprocess
import warnings
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from math import nan

from .history import ZERO

_BRANCH = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.match_case)
_FUNC = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
MAX_BYTES = 2_000_000


def cyclomatic(source: str | bytes) -> float:
    """McCabe summed over the file: one per function plus one per decision point. NaN if it does not parse."""
    if len(source) > MAX_BYTES:
        return nan
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):  # e.g. Python 2 history
        return nan
    total = 0
    for node in ast.walk(tree):
        if isinstance(node, _BRANCH) or isinstance(node, _FUNC):
            total += 1
        elif isinstance(node, ast.BoolOp):
            total += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            total += 1 + len(node.ifs)
    return float(total)


def _batch(repo: str, blobs: list[str]) -> dict[str, float]:
    raw = subprocess.run(["git", "-C", repo, "cat-file", "--batch"], input="\n".join(blobs).encode() + b"\n",
                         capture_output=True, check=True).stdout
    out, at = {}, 0
    for blob in blobs:
        end = raw.index(b"\n", at)
        size = int(raw[at:end].split()[2])
        out[blob] = cyclomatic(raw[end + 1:end + 1 + size])
        at = end + size + 2
    return out


def blob_complexity(repo: str, blobs: Iterable[str], jobs: int = 4) -> dict[str, float]:
    """{blob: complexity}. A missing file (ZERO) has complexity 0."""
    todo = sorted(set(blobs) - {ZERO})
    chunks = [todo[i:i + 400] for i in range(0, len(todo), 400)]
    if len(chunks) <= 2:
        parts = [_batch(repo, c) for c in chunks]
    else:
        with ProcessPoolExecutor(jobs) as pool:
            parts = list(pool.map(_batch, [repo] * len(chunks), chunks))
    return {ZERO: 0.0, **{k: v for p in parts for k, v in p.items()}}
