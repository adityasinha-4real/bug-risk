# bugrisk: spec

**Question:** when a PR is about to merge, does history say it is likelier than its peers to need a later fix?
**Output:** a ranked risk score with reasons. Not "this PR has a bug".

## Decisions
| Topic | Decision | Why |
|---|---|---|
| Unit | first-parent landed change | Same shape as a PR, so training and serving match |
| Labels | R-SZZ, with AG-SZZ as a sensitivity check | R-SZZ was the best of 9 variants in Rosa et al., JSS 2023 |
| Horizon | bug traced within 365 days | Old and new changes get equal time to be caught |
| Training labels | only fixes landed before the cutoff | Using later fixes is the classic leak in this field |
| Split | 4 expanding time windows. Never random, never k-fold | |
| Metric | precision@10%, against base rate and churn | Reviewers have a fixed budget |
| Population | changes touching production `.py` | Docs and test PRs are trivially safe and inflate scores |
| Branch merges | dropped from the population | Not PRs, and they are huge, which flattered churn. A title regex catches most, not all |

## Repos
Inclusion rule, fixed before modelling: mean of at least 20 positives per test fold.

First run, R-SZZ, "rank by lines changed" as the only scorer (mean over 4 folds, 2026-12-23):

| Repo | Role | Positives/fold | Base rate | Churn p@10% |
|---|---|---|---|---|
| scrapy/scrapy | dev | 21 | 5.4% | 23.7% |
| pytest-dev/pytest | dev | 33 | 7.7% | 31.4% |
| celery/celery | dev | 39 | 7.7% | 23.0% |
| sphinx-doc/sphinx | dev | 25 | 4.9% | 20.6% |
| scikit-learn/scikit-learn | holdout | 65 | 5.0% | 21.2% |
| aio-libs/aiohttp | holdout | 27 | 8.4% | 30.5% |
| django/django | holdout, if it passes the rule | not measured: mining exceeded 7 min | | |
| psf/black, pypa/pip, pallets/flask, pallets/click | excluded | 12, 11, 4, 2 | | |

Only the churn baseline has been seen on the holdout repos. No model may be tuned on them.

## Known threats: report them, do not bury them
1. Churn already gives 3.0-4.4x lift. A model that cannot beat it is a valid result.
2. SZZ favours big changes: more lines means more lines to blame. Part of the churn lift is this artefact.
   Also report results within churn quartiles.
3. In the repos above, 33-47% of detected fixes had no blameable line (add-only fixes, or only comments or non-production files removed). Those bugs are missing labels.
4. Fix detection is a title regex. It needs a hand audit (Phase 1).
5. Folds within a repo are not independent, and there are few repos. Give intervals, not just means.
