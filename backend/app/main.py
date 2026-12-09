from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from psycopg.rows import dict_row

from .config import settings
from .db import check_database, migrate
from .jobs import enqueue
from .validation import InvalidRepoUrl


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        migrate()
    except Exception as exc:
        print(f"migration failed: {exc}")
    yield


app = FastAPI(title="AskRepo API", version="0.1.0", lifespan=lifespan)


class RepoRequest(BaseModel):
    url: str


@app.get("/health")
def health() -> dict:
    database = check_database()
    return {
        "status": "ok" if database["ok"] else "degraded",
        "backend": True,
        "database": database,
    }


@app.post("/repos")
def add_repo(body: RepoRequest) -> dict:
    try:
        job_id = enqueue(body.url)
    except InvalidRepoUrl as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"job_id": job_id}


@app.get("/jobs/{job_id}")
def get_job(job_id: int) -> dict:
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT id, url, status, progress, error, created_at, updated_at "
            "FROM jobs WHERE id = %s",
            (job_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return row


@app.get("/repos")
def list_repos() -> list[dict]:
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        return conn.execute(
            """
            SELECT r.id, r.owner, r.name, r.url, r.head_sha,
              (SELECT count(*) FROM commits c WHERE c.repo_id = r.id) AS commits,
              (SELECT count(*) FROM pull_requests p WHERE p.repo_id = r.id) AS pull_requests,
              (SELECT count(*) FROM issues i WHERE i.repo_id = r.id) AS issues
            FROM repos r ORDER BY r.id
            """
        ).fetchall()