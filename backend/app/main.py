from fastapi import FastAPI

from .db import check_database

app = FastAPI(title="AskRepo API", version="0.1.0")


@app.get("/health")
def health() -> dict:
    database = check_database()
    return {
        "status": "ok" if database["ok"] else "degraded",
        "backend": True,
        "database": database,
    }