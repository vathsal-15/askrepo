import os
from threading import Thread

import uvicorn


if __name__ == "__main__":
    os.environ["ASKREPO_TEXT_SEARCH_ONLY"] = "1"
    os.environ.setdefault("ASKREPO_MAX_COMMITS", "250")

    from .worker import main as run_worker

    Thread(target=run_worker, name="indexing-worker", daemon=True).start()
    uvicorn.run("app.main:app", host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
