"""Evaluate every configuration, log it, and write reports/dev.json, reports/dev.md and config/final.json."""
from pathlib import Path

from bugrisk.experiments import run_all
from bugrisk.report import render

ROOT = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    (ROOT / "reports" / "dev.md").write_text(render(run_all(ROOT)), encoding="utf-8", newline="\n")
