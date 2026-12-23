# Running the GitHub App

Task 5.5 is a human step: register the App and install it on a test repo. Nothing here does it for you.

1. Create a GitHub App. Permissions: **Contents: read**, **Pull requests: read and write**. Event: **Pull request**.
   Set a webhook secret and point the webhook URL at `https://<your host>/webhook`.
2. Save the private key outside git (`*.pem` and `.env` are ignored) and set these variables:

| Variable | Meaning |
|---|---|
| `BUGRISK_WEBHOOK_SECRET` | the webhook secret (web) |
| `BUGRISK_APP_ID` | the numeric App ID (worker) |
| `BUGRISK_PRIVATE_KEY_PATH` | path to the private key (worker) |
| `BUGRISK_STATE` | folder for the queue and bare clones, default `data/app` |
| `BUGRISK_HOST`, `BUGRISK_PORT` | where the web process listens, default `127.0.0.1:8000` |

3. Install and start both processes:

        .venv/Scripts/python -m pip install -e ".[app,ml]"
        .venv/Scripts/python -m bugrisk.app web
        .venv/Scripts/python -m bugrisk.app worker

The frozen configuration trains on the dev repos as well as the installed one, so the worker needs `data/`
(`scripts/mine_all.py`, then `scripts/build_features.py`).

The first PR of a repo is slow: the worker mines its history and fits a model, then keeps the model for a week.
PR code is fetched into a bare clone and read through git. It is never checked out, imported or run.
