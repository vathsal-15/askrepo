import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg.rows import dict_row

from .config import settings
from .rate_limit import limit_questions

router = APIRouter(prefix="/repos/{repo_id}/files", dependencies=[Depends(limit_questions)])


def repository_url(conn: psycopg.Connection, repo_id: int) -> str:
    row = conn.execute("SELECT url FROM repos WHERE id = %s", (repo_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Repository not found")
    return row["url"]


@router.get("")
def list_files(repo_id: int, q: str = Query(default="", max_length=400)) -> list[dict]:
    if "\0" in q:
        raise HTTPException(400, "Enter a valid file name.")
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        repository_url(conn, repo_id)
        return conn.execute(
            """
            WITH paths AS (
                SELECT path FROM repo_files WHERE repo_id = %s
                UNION
                SELECT metadata->>'path' AS path FROM chunks
                WHERE repo_id = %s AND kind IN ('code', 'doc')
                UNION
                SELECT f.path FROM commit_files f JOIN commits c ON f.commit_id = c.id
                WHERE c.repo_id = %s
                UNION
                SELECT f.previous_path FROM commit_files f JOIN commits c ON f.commit_id = c.id
                WHERE c.repo_id = %s AND f.previous_path IS NOT NULL
            )
            SELECT path FROM paths
            WHERE path IS NOT NULL AND strpos(lower(path), lower(%s)) > 0
            ORDER BY path LIMIT 60
            """,
            (repo_id, repo_id, repo_id, repo_id, q.strip()),
        ).fetchall()


@router.get("/source")
def source_preview(repo_id: int, url: str = Query(min_length=1, max_length=2200)) -> dict:
    if "\x00" in url:
        raise HTTPException(400, "Enter a valid source link.")
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT kind, title, content, metadata FROM chunks "
            "WHERE repo_id = %s AND url = %s ORDER BY length(content) DESC, id LIMIT 1",
            (repo_id, url),
        ).fetchone()
    if not row:
        raise HTTPException(404, "This excerpt is no longer in the index. You can still open its GitHub link.")
    metadata = row["metadata"]
    path = metadata.get("path")
    content = row["content"]
    if path:
        content = content.removeprefix(f"File: {path}\n")
    return {
        "kind": row["kind"], "title": row["title"], "path": path,
        "language": metadata.get("language"), "start_line": metadata.get("start_line"),
        "end_line": metadata.get("end_line"), "content": content[:16000],
    }


@router.get("/history")
def timeline(
    repo_id: int,
    path: str = Query(min_length=1, max_length=400),
    offset: int = Query(default=0, ge=0, le=5000),
) -> dict:
    if "\0" in path:
        raise HTTPException(400, "Enter a valid file path.")
    page_size = 20
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        base = repository_url(conn, repo_id)
        rows = conn.execute(
            """
            SELECT c.sha, c.author_name AS author, c.authored_at AS date, c.message,
                   f.path, f.previous_path, f.change_type, f.additions, f.deletions
            FROM commit_files f JOIN commits c ON f.commit_id = c.id
            WHERE c.repo_id = %s AND (f.path = %s OR f.previous_path = %s)
            ORDER BY c.authored_at DESC NULLS LAST, c.id DESC, f.id DESC
            LIMIT %s OFFSET %s
            """,
            (repo_id, path, path, page_size + 1, offset),
        ).fetchall()
    return {
        "changes": [
            {**row, "url": f"{base}/commit/{row['sha']}", "message": (row["message"] or "").split("\n", 1)[0]}
            for row in rows[:page_size]
        ],
        "next_offset": offset + page_size if len(rows) > page_size else None,
    }
