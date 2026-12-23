"""python -m bugrisk.app web     receive webhooks
python -m bugrisk.app worker  score and comment

Settings come from the environment, see docs/APP.md."""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from .github import GitHub
from .queue import Queue
from .webhook import create_app
from .worker import Worker


def main() -> int:
    if sys.argv[1:] not in (["web"], ["worker"]):
        print(__doc__, file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO)
    state = Path(os.environ.get("BUGRISK_STATE", "data/app"))
    state.mkdir(parents=True, exist_ok=True)
    queue = Queue(state / "queue.sqlite")
    if sys.argv[1] == "web":
        import uvicorn
        uvicorn.run(create_app(os.environ["BUGRISK_WEBHOOK_SECRET"], queue),
                    host=os.environ.get("BUGRISK_HOST", "127.0.0.1"), port=int(os.environ.get("BUGRISK_PORT", "8000")))
    else:
        key = Path(os.environ["BUGRISK_PRIVATE_KEY_PATH"]).read_text(encoding="utf-8")
        Worker(queue, GitHub(os.environ["BUGRISK_APP_ID"], key), state / "clones").run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
