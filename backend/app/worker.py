import time

import psycopg

from .clone import CloneError, clone_repo
from .config import settings
from .db import migrate
from .github_api import GitHubError, ingest_prs_and_issues
from .chunker import build_chunks
from .code_chunks import collect_code_chunks
from .docs_chunks import collect_doc_chunks
from .ingest import ingest_commits
from .validation import InvalidRepoUrl, parse_github_url

POLL_SECONDS = 2


def log(message: str) -> None:
    print(message, flush=True)


def set_job(job_id: int, **fields) -> None:
    columns = ", ".join(f"{k} = %s" for k in fields)
    with psycopg.connect(settings.database_url) as conn:
        conn.execute(
            f"UPDATE jobs SET {columns}, updated_at = now() WHERE id = %s",
            (*fields.values(), job_id),
        )


def claim_job():
    with psycopg.connect(settings.database_url) as conn:
        return conn.execute(
            """
            UPDATE jobs SET status = 'running', progress = 'Starting', updated_at = now()
            WHERE id = (
              SELECT id FROM jobs WHERE status = 'queued'
              ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1
            )
            RETURNING id, url
            """
        ).fetchone()


def run_job(job_id: int, url: str) -> None:
    try:
        owner, name = parse_github_url(url)
        set_job(job_id, progress="Cloning repository")
        info = clone_repo(owner, name)
        set_job(job_id, progress=f"Reading {info['commit_count']} commits")
        result = ingest_commits(owner, name, info)
        set_job(job_id, repo_id=result["repo_id"], progress="Fetching pull requests and issues")
        extra = ingest_prs_and_issues(owner, name)
        set_job(job_id, progress="Embedding chunks")
        code = collect_code_chunks(owner, name, info["path"], info["head_sha"])
        docs = collect_doc_chunks(owner, name, info["path"], info["head_sha"], info["default_branch"])
        chunk_result = build_chunks(result["repo_id"], code + docs)
        summary = (
            f"{result['commits']} commits, {result['files']} file changes, "
            f"{extra['pull_requests']} PRs, {extra['issues']} issues"
        )
        summary += f", {chunk_result['chunks']} chunks embedded"
        set_job(job_id, status="done", progress=summary, error=None)
        log(f"job {job_id} done: {summary}")
    except (InvalidRepoUrl, CloneError, GitHubError) as exc:
        set_job(job_id, status="failed", error=str(exc)[:300])
        log(f"job {job_id} failed: {exc}")
    except Exception as exc:
        set_job(job_id, status="failed", error="Unexpected error while indexing")
        log(f"job {job_id} crashed: {exc!r}")


def main() -> None:
    migrate()
    with psycopg.connect(settings.database_url) as conn:
        conn.execute("UPDATE jobs SET status = 'queued' WHERE status = 'running'")
    log("worker started")
    while True:
        try:
            job = claim_job()
        except Exception as exc:
            log(f"queue error: {exc!r}")
            time.sleep(POLL_SECONDS)
            continue
        if job is None:
            time.sleep(POLL_SECONDS)
            continue
        log(f"job {job[0]} started: {job[1]}")
        run_job(job[0], job[1])


if __name__ == "__main__":
    main()