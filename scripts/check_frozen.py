"""Fails if the evaluation harness changed. Only a human updates these hashes."""
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FROZEN = {
    "src/bugrisk/evaluate.py": "760590167d2e13db1c5724c87b132a4ee3916831808da0d0a5835d7070389dba",
    "tests/test_evaluate.py": "804a86b1ce14d44a531b92748fdafddd4d8989114977b39c9b96bd13f5ddc592",
}
bad = [p for p, want in FROZEN.items()
       if hashlib.sha256((ROOT / p).read_bytes().replace(b"\r\n", b"\n")).hexdigest() != want]
print("FROZEN FILES CHANGED: " + ", ".join(bad) if bad else "frozen: ok")
sys.exit(bool(bad))
