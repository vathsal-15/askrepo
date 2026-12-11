import json
from collections.abc import Callable

import psycopg

from .embeddings import TEXT_SEARCH_ONLY, embed_texts

STORE_LIMIT = 4000
EMBED_LIMIT = 1500
DIFF_BUDGET = 2500
MAX_LISTED_FILES = 30
BATCH = 64


def commit_chunk(repo_url: str, c: dict, files: list[dict]) -> dict:
    message = (c["message"] or "").strip()
    lines = message.split("\n")
    title = lines[0][:200] or c["sha"][:7]
    parts = [message]
    if files:
        parts.append("Files changed:")
        for f in files[:MAX_LISTED_FILES]:
            parts.append(f"- {f['path']} ({f['change_type']}, +{f['additions']} -{f['deletions']})")
        budget = DIFF_BUDGET
        for f in files:
            if budget <= 0:
                break
            snippet = (f["diff"] or "")[:budget]
            if snippet:
                parts.append(f"Diff of {f['path']}:\n{snippet}")
                budget -= len(snippet)
    return {
        "kind": "commit",
        "ref_key": c["sha"],
        "title": title,
        "content": "\n".join(parts)[:STORE_LIMIT],
        "url": f"{repo_url}/commit/{c['sha']}",
        "metadata": {
            "sha": c["sha"],
            "author": c["author_name"],
            "date": c["authored_at"].isoformat() if c["authored_at"] else None,
            "files": [f["path"] for f in files[:MAX_LISTED_FILES]],
        },
    }


def discussion_text(item: dict) -> str:
    body = item["body"] or item["title"] or "(no description)"
    if item.get("comments"):
        body = body[:1000] + "\n\nDiscussion:\n" + item["comments"] + "\n\n" + body[1000:]
    return body[:STORE_LIMIT]


def pr_chunk(p: dict) -> dict:
    return {
        "kind": "pr",
        "ref_key": str(p["number"]),
        "title": f"PR #{p['number']}: {p['title']}"[:200],
        "content": discussion_text(p),
        "url": p["url"],
        "metadata": {
            "number": p["number"],
            "state": p["state"],
            "author": p["author"],
            "date": p["created_at"].isoformat() if p["created_at"] else None,
            "merged": p["merged_at"] is not None,
        },
    }


def issue_chunk(i: dict) -> dict:
    return {
        "kind": "issue",
        "ref_key": str(i["number"]),
        "title": f"Issue #{i['number']}: {i['title']}"[:200],
        "content": discussion_text(i),
        "url": i["url"],
        "metadata": {
            "number": i["number"],
            "state": i["state"],
            "author": i["author"],
            "date": i["created_at"].isoformat() if i["created_at"] else None,
        },
    }


def embed_text(ch: dict) -> str:
    return f"{ch['title']}\n{ch['content']}"[:EMBED_LIMIT]


def build_chunks(
    connection: psycopg.Connection, repo_id: int, extra: list[dict],
    report: Callable[[int, int], None],
) -> dict:
    with connection.cursor(row_factory=psycopg.rows.dict_row) as conn:
        repo = conn.execute("SELECT url FROM repos WHERE id = %s", (repo_id,)).fetchone()
        if repo is None:
            raise ValueError("Unknown repo")
        commits = conn.execute(
            "SELECT id, sha, author_name, authored_at, message FROM commits "
            "WHERE repo_id = %s ORDER BY authored_at",
            (repo_id,),
        ).fetchall()
        files_by_commit: dict[int, list[dict]] = {}
        for f in conn.execute(
            "SELECT f.commit_id, f.path, f.change_type, f.additions, f.deletions, f.diff "
            "FROM commit_files f JOIN commits c ON c.id = f.commit_id WHERE c.repo_id = %s",
            (repo_id,),
        ).fetchall():
            files_by_commit.setdefault(f["commit_id"], []).append(f)
        prs = conn.execute("SELECT * FROM pull_requests WHERE repo_id = %s", (repo_id,)).fetchall()
        issues = conn.execute("SELECT * FROM issues WHERE repo_id = %s", (repo_id,)).fetchall()

    chunks = [commit_chunk(repo["url"], c, files_by_commit.get(c["id"], [])) for c in commits]
    chunks += [pr_chunk(p) for p in prs]
    chunks += [issue_chunk(i) for i in issues]
    chunks += extra
    report(0, len(chunks))

    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM chunks WHERE repo_id = %s", (repo_id,))
        for start in range(0, len(chunks), BATCH):
            batch = chunks[start:start + BATCH]
            vectors = [None] * len(batch) if TEXT_SEARCH_ONLY else embed_texts([embed_text(ch) for ch in batch])
            cursor.executemany(
                "INSERT INTO chunks (repo_id, kind, ref_key, title, content, url, metadata, embedding) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector)",
                [
                    (
                        repo_id, ch["kind"], ch["ref_key"], ch["title"], ch["content"],
                        ch["url"], json.dumps(ch["metadata"]), str(vec) if vec is not None else None,
                    )
                    for ch, vec in zip(batch, vectors)
                ],
            )
            report(start + len(batch), len(chunks))
    return {
        "chunks": len(chunks),
        "commits": len(commits),
        "pull_requests": len(prs),
        "issues": len(issues),
    }