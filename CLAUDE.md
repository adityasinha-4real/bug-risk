# bugrisk
Read SPEC.md for decisions and PLAN.md for the current phase. Python 3.10+, src layout.

Verify: `python scripts/check_frozen.py && ruff check . && pytest -q`

## Loop protocol
1. Take the first unchecked task in the phase you were given. One task at a time.
2. Write the failing test first, then the code.
3. Run Verify and paste its real output. Tick the task only when its "Done when" is shown in the output.
4. Commit: `P<phase>.<task>: <what>`. Append 1-3 lines to NOTES.md: what you learned, what surprised you.
5. Same failure 3 times: write it under "Blocked" in NOTES.md and stop.

## Hard rules
- Never edit evaluate.py, test_evaluate.py or check_frozen.py. If one looks wrong, stop and say so.
- A metric is never a target. Do not retry seeds, k, folds, repos or horizons to raise a number.
  Log every configuration you evaluate in reports/experiments.csv, including the bad ones.
- Do not clone, mine or open holdout repos before Phase 4.
- Features use only what was known when the change landed. Every feature group needs the truncation test (P2.1).
- If p@10% exceeds 0.8 or doubles after one change, assume leakage and find it.
- Never run, import or install code from an analysed repo or PR. Read it through git only.
- Tasks marked HUMAN are not yours. Stop there. Never fill in audit verdicts.
- No push, no secrets in the repo.
