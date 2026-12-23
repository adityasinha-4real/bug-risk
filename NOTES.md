# Notes

## Learned
- Setup: Python 3.11 in .venv. pytest-xdist added so Verify runs the suite in parallel (40s to 12s on Windows).
- P1.1: R-SZZ is AG-SZZ filtered to the latest change per fix, so both variants cost one round of blames (tested equal).
  Positives per fold match the SPEC table (21/33/39/25). 33-41% of detected fixes have nothing to blame.
- P1.2/1.3: audit_sample.py refuses to overwrite reports/audit.csv, because it may hold hand-entered verdicts.
- P2.1: the cut repo is a real clone fetched up to c, not a rev argument, so no route to the future is left open.
- P2.3: HEAD's .mailmap leaks. git applies it to all of history, so identities use the .mailmap in force BEFORE c.
  A merge commit is authored by the merger, so the author of a merged PR is the author of the branch's last commit.
- P2.4: decision: "prior fixes" = earlier landed changes with a fix title that touched the file. History follows renames.
- P2.5: decision: test files count as coupled partners; changes of more than 30 .py files are not learned from.
- P2.6: decision: complexity is summed over the change's files and is NaN if any file does not parse. That is 9-23% of
  rows, mostly Python 2 history, so the NaN share falls over time.
- P2.2-2.6 share one pass (features.py) and were developed together, so they are one commit.
- P3 design, fixed before any result: small grids, seed 0, tuning on the last quarter of the training window by average
  precision, final = learned model with the best mean dev p@10% on R labels (churn is the reference, not a candidate).
- P3.1-3.3 result: 0 of 16 model/repo pairs clearly beat churn and 0 clearly lose. Best mean is xgboost/pooled, about one
  point above churn. Leaving out the size group hurts most; the other groups move the mean by about a point or less.
- P3.1 surprise: xgboost with subsampling is not reproducible across thread counts, even with a seed. Going from 2 threads
  to 1 (for speed) moved p@10% by up to 2.9 points. Both sets of runs are in experiments.csv. One thread is now fixed,
  and a rerun reproduces every number.
- P3.3: the bootstrap covers the test sample only, so the intervals are if anything too narrow.
- P5.1: a PR is scored as the tree `git merge-tree` says it would land, so main moving on does not distort its size.
  With conflicts there is no such tree, so the diff from the merge base is used. 20 of 20 replays are identical.
- P5.1: decision: no score below 200 production changes or 20 linked changes. The 20 is the SPEC inclusion rule.
- P5.2: decision: the queue and delivery IDs live in one SQLite file, with one row per PR. A force-push replaces a waiting
  job and is not lost if it arrives while the old one runs.
- P5.3: anyone can paste the comment marker, so the App only edits comments GitHub attributes to it.
- P5.4: the payloads are trimmed, hand-written files in GitHub's documented shape, NOT captured from a live App (that
  needs the HUMAN task 5.5). Replace them with real deliveries once the App is registered.
- P6: static export that reads web/data/*.json, written by scripts/export_web.py. A test fails if dev.md or results.json
  no longer matches dev.json.
- P6.2: decision: with no installed App there are no real PRs, so the list shows the latest 25 landed changes per dev repo
  replayed as PRs, scored by a model fitted only on what was known before the first of them.
- Audit page for 1.4 (scripts/audit_view.py): blame's original line numbers and file names locate the lines in the inducing
  diff, even after a rename. On all 60 links the highlighted lines equal the mined n_lines on both sides.
  The page is git-ignored (third-party code, regenerated in seconds). Answers are saved in the browser per CSV content.

## Blocked
Nothing is blocked. Waiting on a human: 1.4, 4.1, 4.2 and 5.5.
