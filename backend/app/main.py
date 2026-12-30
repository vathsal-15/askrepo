from contextlib import asynccontextmanager
from hmac import compare_digest
import os
import re
from psycopg.types.json import Jsonb

from fastapi import Request
from fastapi.responses import JSONResponse

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query, Response
from pydantic import BaseModel, Field
from psycopg.rows import dict_row

from .ask import router as ask_router
from .config import settings
from .db import check_database, migrate
from .file_history import router as file_router
from .filters import SOURCE_KINDS, SearchFilters
from .jobs import INDEX_QUEUE_LOCK, QueueFull, enqueue
from .rate_limit import limit_indexing, limit_questions
from .repo_versions import router as versions_router
from .search import hybrid_search
from .validation import InvalidRepoUrl
from .workspaces import connect_workspaces, resolve


@asynccontextmanager
async def lifespan(app: FastAPI):
    migrate()
    yield


app = FastAPI(title="AskRepo API", version="1.0.0", lifespan=lifespan)
app.include_router(ask_router)
app.include_router(file_router)
app.include_router(versions_router)

proxy_token = os.environ.get("ASKREPO_PROXY_TOKEN", "")


@app.middleware("http")
async def authenticate_proxy(request: Request, call_next):
    if proxy_token and request.url.path != "/health":
        provided = request.headers.get("x-askrepo-proxy-token", "")
        if not compare_digest(provided.encode(), proxy_token.encode()):
            return JSONResponse({"detail": "Unauthorized upstream request."}, status_code=401)
        request.state.proxy_client = request.headers.get("x-askrepo-client-ip")
    path = request.url.path.rstrip("/")
    if request.method != "GET" or path == "/workspace" or path.startswith("/jobs/"):
        user = request.headers.get("x-askrepo-user", "")
        if not proxy_token or not re.fullmatch(r"(google|github):[0-9]{1,64}", user):
            return JSONResponse({"detail": "Sign in to continue."}, status_code=401)
        request.state.subject = user
    return await call_next(request)


class Workspace(BaseModel):
    revision: int = Field(ge=0)
    history: dict[str, dict]


@app.post("/connect")
def connect_accounts(request: Request) -> dict:
    partner = request.headers.get("x-askrepo-partner", "")
    google, github = sorted([request.state.subject, partner], reverse=True)
    if not re.fullmatch(r"google:[0-9]{1,64}", google) or not re.fullmatch(r"github:[0-9]{1,64}", github):
        raise HTTPException(400, "Both providers are required.")
    with psycopg.connect(settings.database_url) as conn:
        connect_workspaces(conn, google, github)
    return {"linked": True}


@app.get("/workspace")
def get_workspace(request: Request) -> dict:
    with psycopg.connect(settings.database_url) as conn:
        subject, linked = resolve(conn, request.state.subject)
        row = conn.execute(
            "SELECT revision, history FROM user_workspaces WHERE subject = %s",
            (subject,),
        ).fetchone()
        return {"revision": row[0] if row else 0, "history": row[1] if row else {}, "linked": linked}


@app.post("/workspace")
def save_workspace(request: Request, body: Workspace) -> dict:
    with psycopg.connect(settings.database_url) as conn:
        subject, _ = resolve(conn, request.state.subject)
        conn.execute("INSERT INTO user_workspaces (subject) VALUES (%s) ON CONFLICT DO NOTHING", (subject,))
        saved = conn.execute(
            "UPDATE user_workspaces SET history = %s, revision = revision + 1, updated_at = now() "
            "WHERE subject = %s AND revision = %s RETURNING revision",
            (Jsonb(body.history), subject, body.revision),
        ).fetchone()
        if not saved:
            raise HTTPException(409, "Another device updated your chats. Reload before editing.")
        return {"revision": saved[0]}


class RepoRequest(BaseModel):
    url: str = Field(min_length=1, max_length=200)


@app.get("/health")
def health() -> dict:
    database = check_database()
    return {
        "status": "ok" if database["ok"] else "degraded",
        "backend": True,
        "database": database,
    }


@app.post("/repos", dependencies=[Depends(limit_indexing)])
def add_repo(body: RepoRequest) -> dict:
    try:
        job_id = enqueue(body.url)
    except InvalidRepoUrl as exc:
        raise HTTPException(400, str(exc)) from exc
    except QueueFull as exc:
        raise HTTPException(503, str(exc), headers={"Retry-After": "60"}) from exc
    return {"job_id": job_id}


@app.get("/jobs/{job_id}")
def get_job(job_id: int) -> dict:
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT id, url, status, progress, progress_percent, error, repo_id, created_at, updated_at "
            "FROM jobs WHERE id = %s",
            (job_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Job not found")
    return row


@app.get("/repos")
def list_repos(request: Request) -> list[dict]:
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        return conn.execute(
            """
            SELECT r.id, r.owner, r.name, r.url, r.head_sha, r.file_index_version, r.default_branch,
              (SELECT max(j.updated_at) FROM jobs j WHERE j.repo_id = r.id AND j.status = 'done') AS indexed_at,
              %s AS can_remove,
              EXISTS (SELECT 1 FROM chunks x WHERE x.repo_id = r.id) AS ready,
              (SELECT count(*) FROM commits c WHERE c.repo_id = r.id) AS commits,
              (SELECT count(*) FROM pull_requests p WHERE p.repo_id = r.id) AS pull_requests,
              (SELECT count(*) FROM issues i WHERE i.repo_id = r.id) AS issues
            FROM repos r ORDER BY r.owner, r.name
            """,
            (settings.allow_repository_removal and bool(proxy_token) and bool(os.getenv("ASKREPO_ADMIN_SUBJECT"))
             and request.headers.get("x-askrepo-user") == os.getenv("ASKREPO_ADMIN_SUBJECT"),),
        ).fetchall()


@app.delete("/repos/{repo_id}", status_code=204)
def remove_repo(repo_id: int, request: Request) -> Response:
    if not settings.allow_repository_removal or request.state.subject != os.getenv("ASKREPO_ADMIN_SUBJECT"):
        raise HTTPException(403, "Repository removal is available on the local AskRepo setup.")

    with psycopg.connect(settings.database_url) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (INDEX_QUEUE_LOCK,))
        repo = conn.execute("SELECT url FROM repos WHERE id = %s", (repo_id,)).fetchone()
        if repo is None:
            return Response(status_code=204)

        # Enqueue shares the advisory lock. Lock queued rows so the worker cannot start them mid-removal.
        matching_job = "repo_id = %s OR (repo_id IS NULL AND lower(url) = lower(%s))"
        job_values = (repo_id, repo[0])
        active = conn.execute(
            f"SELECT status FROM jobs WHERE ({matching_job}) AND status IN ('queued', 'running') FOR UPDATE",
            job_values,
        ).fetchall()
        if any(status == "running" for (status,) in active):
            raise HTTPException(409, "This repository is still indexing. Try again when indexing finishes.")

        conn.execute(f"DELETE FROM jobs WHERE {matching_job}", job_values)
        conn.execute("DELETE FROM repos WHERE id = %s", (repo_id,))
    return Response(status_code=204)


class SearchRequest(SearchFilters):
    repo_id: int = Field(gt=0)
    q: str = Field(min_length=1, max_length=300)
    limit: int = Field(default=10, ge=1, le=20)
    kinds: str | None = Field(default=None, max_length=100)


@app.get("/search", dependencies=[Depends(limit_questions)])
def search(query: SearchRequest = Query()) -> list[dict]:
    repo_id, q, limit, kinds = query.repo_id, query.q, query.limit, query.kinds
    filters = SearchFilters.model_validate(query.model_dump())
    kind_list = [kind.strip() for kind in kinds.split(",") if kind.strip()] if kinds else None
    if kinds and (not kind_list or not set(kind_list) <= set(SOURCE_KINDS)):
        raise HTTPException(400, f"kinds must be from: {', '.join(SOURCE_KINDS)}")
    if not q.strip() or "\0" in q:
        raise HTTPException(400, "Enter a valid search query.")
    with psycopg.connect(settings.database_url) as conn:
        exists = conn.execute("SELECT 1 FROM repos WHERE id = %s", (repo_id,)).fetchone()
    if exists is None:
        raise HTTPException(404, "Repository not found")
    return [
        {
            "id": row["id"],
            "kind": row["kind"],
            "title": row["title"],
            "snippet": row["content"][:500],
            "url": row["url"],
            "metadata": row["metadata"],
            "score": round(row["score"], 4),
            "sources": row["sources"],
        }
        for row in hybrid_search(repo_id, q, limit=limit, kinds=kind_list, filters=filters)
    ]
