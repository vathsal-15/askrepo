import logging
import time
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg

from .chunker import build_chunks
from .clone import CloneError, clone_repo
from .code_chunks import collect_file_chunks, list_tree
from .config import settings
from .db import migrate
from .docs_chunks import overview_chunk
from .github_api import GitHubError, fetch_discussions, save_discussions
from .ingest import ingest_commits
from .validation import InvalidRepoUrl, parse_github_url

POLL_SECONDS = 2
WORKER_LOCK = 420012
log = logging.getLogger("askrepo.worker")


def set_job(job_id: int, **fields) -> None:
    columns = ", ".join(f"{key} = %s" for key in fields)
    with psycopg.connect(settings.database_url) as conn:
        conn.execute(
            f"UPDATE jobs SET {columns}, updated_at = now() WHERE id = %s",
            (*fields.values(), job_id),
        )


def claim_job(conn: psycopg.Connection):
    return conn.execute(
        """
        UPDATE jobs SET status = 'running', progress = 'Starting', progress_percent = 1, updated_at = now()
        WHERE id = (
          SELECT id FROM jobs WHERE status = 'queued'
          ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1
        )
        RETURNING id, url
        """
    ).fetchone()


def run_job(job_id: int, url: str) -> None:
    percent = 1

    def report(value: int, message: str) -> None:
        nonlocal percent
        if value > percent:
            set_job(job_id, progress=message, progress_percent=value)
            percent = value

    def file_progress(done: int, total: int) -> None:
        report(33 + 34 * done // max(total, 1), f"Scanned {done} of {total} files")

    def commit_progress(done: int, total: int) -> None:
        report(68 + 6 * min(done, total) // max(total, 1), f"Read {done} of {total} commits")

    def embedding_progress(done: int, total: int) -> None:
        report(75 + 24 * done // max(total, 1), f"Indexed {done} of {total} source chunks")

    try:
        owner, name = parse_github_url(url)
        with TemporaryDirectory(prefix="askrepo-") as temporary:
            report(3, "Cloning repository")
            info = clone_repo(owner, name, Path(temporary) / "repo")
            report(16, "Fetching pull requests")
            pulls, issues, comments_unavailable = fetch_discussions(owner, name, report)
            report(32, "Listing tracked files")
            entries = list_tree(info["path"])
            file_progress(0, len(entries))
            chunks, files = collect_file_chunks(owner, name, info["path"], info["head_sha"], entries, file_progress)
            chunks.append(overview_chunk(owner, name, info["default_branch"], entries))

            with psycopg.connect(settings.database_url) as conn:
                commit_progress(0, info["commit_count"])
                result = ingest_commits(conn, owner, name, info, commit_progress)
                repo_id = result["repo_id"]
                save_discussions(conn, repo_id, pulls, issues)
                conn.execute("DELETE FROM repo_files WHERE repo_id = %s", (repo_id,))
                with conn.cursor() as cursor:
                    cursor.executemany(
                        "INSERT INTO repo_files (repo_id, path, content_status) VALUES (%s, %s, %s) "
                        "ON CONFLICT (repo_id, path) DO UPDATE SET content_status = EXCLUDED.content_status",
                        [(repo_id, path, status) for path, status in files],
                    )
                statistics = build_chunks(conn, repo_id, chunks, embedding_progress)
                conn.execute(
                    "UPDATE repos SET index_revision = index_revision + 1, file_index_version = 1 WHERE id = %s",
                    (repo_id,),
                )
                conn.execute("DELETE FROM answer_cache WHERE repo_id = %s", (repo_id,))
                coverage = Counter(status for _, status in files)
                summary = (
                    f"{coverage['indexed']} of {len(files)} files indexed, "
                    f"{result['commits']} commits, {statistics['chunks']} searchable sources."
                )
                if len(files) > coverage["indexed"]:
                    summary += (
                        f" Skipped {coverage['binary']} binary, {coverage['empty']} empty, "
                        f"and {coverage['oversize']} files over 2 MiB."
                    )
                if comments_unavailable:
                    summary += f". Comments were unavailable for {comments_unavailable} discussions."
                conn.execute(
                    "UPDATE jobs SET status = 'done', repo_id = %s, progress = %s, "
                    "progress_percent = 100, error = NULL, "
                    "updated_at = now() WHERE id = %s",
                    (repo_id, summary, job_id),
                )
        log.info("Job %s finished. %s", job_id, summary)
    except (InvalidRepoUrl, CloneError, GitHubError) as exc:
        set_job(job_id, status="failed", error=str(exc)[:300])
        log.warning("Job %s failed. %s", job_id, exc)
    except Exception:
        set_job(job_id, status="failed", error="Indexing failed. Please try again.")
        log.exception("Job %s failed", job_id)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    while True:
        try:
            migrate()
            with psycopg.connect(settings.database_url, autocommit=True) as conn:
                if conn.execute("SELECT pg_try_advisory_lock(%s)", (WORKER_LOCK,)).fetchone()[0]:
                    conn.execute(
                        "UPDATE jobs SET status = 'queued', progress = NULL, progress_percent = 0, updated_at = now() "
                        "WHERE status = 'running'"
                    )
                    log.info("Worker ready")
                    while True:
                        job = claim_job(conn)
                        if job is None:
                            time.sleep(POLL_SECONDS)
                        else:
                            run_job(*job)
        except psycopg.Error:
            log.exception("Worker database connection failed")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
