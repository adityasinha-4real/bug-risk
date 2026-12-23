"""python -m bugrisk mine repos/click --out data/click
python -m bugrisk baseline data/click"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .audit import audit
from .evaluate import evaluate
from .gitio import first_parent_history
from .mining import change_table, load_mined, write_mined
from .szz import run_szz


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="bugrisk")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mine")
    m.add_argument("repo")
    m.add_argument("--out", required=True)
    m.add_argument("--variant", choices=["ag", "r"], default="r")
    b = sub.add_parser("baseline")
    b.add_argument("data")
    sub.add_parser("audit").add_argument("csv")
    a = ap.parse_args(argv)

    if a.cmd == "mine":
        history = first_parent_history(a.repo)
        print(write_mined(Path(a.out), change_table(a.repo, history), run_szz(a.repo, history, a.variant), history))
    elif a.cmd == "audit":
        try:
            print(audit(a.csv).round(3).to_string(index=False))
        except ValueError as e:
            print(f"refusing: {e}", file=sys.stderr)
            return 1
    else:
        ch, lk = load_mined(a.data)
        scorers = {
            "churn": lambda tr, y, te: (te.added + te.deleted).to_numpy(float),
        }
        for name, fn in scorers.items():
            t = evaluate(ch, lk, fn)
            print(f"\n[{name}]\n{t.round(3).to_string(index=False)}")
            print(f"mean base={t.base_rate.mean():.3f} p@10%={t.precision_at_k.mean():.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
