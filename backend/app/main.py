from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel
from psycopg.rows import dict_row

from .config import settings
from .db import check_database, migrate
from .jobs import enqueue
from .search import hybrid_search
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
            "SELECT id, url, status, progress, error, repo_id, created_at, updated_at "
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

VALID_KINDS = {"commit", "pr", "issue", "code", "doc", "overview"}
SNIPPET_CHARS = 500


@app.get("/search")
def search(
    repo_id: int,
    q: str = Query(min_length=1, max_length=300),
    limit: int = Query(default=10, ge=1, le=20),
    kinds: str | None = None,
) -> list[dict]:
    kind_list = None
    if kinds:
        kind_list = [k.strip() for k in kinds.split(",") if k.strip()]
        if not kind_list or not set(kind_list) <= VALID_KINDS:
            raise HTTPException(status_code=400, detail="kinds must be from: commit, pr, issue, code, doc, overview")
    with psycopg.connect(settings.database_url) as conn:
        exists = conn.execute("SELECT 1 FROM repos WHERE id = %s", (repo_id,)).fetchone()
    if exists is None:
        raise HTTPException(status_code=404, detail="Repository not found")
    results = hybrid_search(repo_id, q, limit=limit, kinds=kind_list)
    return [
        {
            "id": r["id"],
            "kind": r["kind"],
            "title": r["title"],
            "snippet": r["content"][:SNIPPET_CHARS],
            "url": r["url"],
            "metadata": r["metadata"],
            "score": round(r["score"], 4),
            "sources": r["sources"],
        }
        for r in results
    ]
from .ask import router as ask_router
app.include_router(ask_router)
