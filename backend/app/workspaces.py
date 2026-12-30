import json
import uuid

from fastapi import HTTPException, Request
import psycopg
from .config import settings
from psycopg.types.json import Jsonb


def resolve(conn, subject):
    # Lock both reads and writes against a concurrent merge.
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (subject,))
    link = conn.execute(
        "SELECT google_subject FROM workspace_links WHERE google_subject = %s OR github_subject = %s",
        (subject, subject),
    ).fetchone()
    if not link:
        return subject, False
    return (link["google_subject"] if isinstance(link, dict) else link[0]), True


def merge_history(first, second):
    merged = dict(first)
    for repo, incoming in second.items():
        if repo not in merged:
            merged[repo] = incoming
            continue
        current = merged[repo]
        chats = list(current["chats"])
        existing = {chat["id"]: chat for chat in chats}
        for chat in incoming["chats"]:
            if chat["id"] in existing:
                if existing[chat["id"]] == chat:
                    continue
                chat = {**chat, "id": str(uuid.uuid4())}
            chats.append(chat)
        merged[repo] = {**current, "chats": chats}
    if len(json.dumps(merged, ensure_ascii=False, separators=(",", ":")).encode()) > 3 * 1024 * 1024 - 128:
        raise HTTPException(413, "Combined chat storage exceeds 3 MiB. Reduce your history before connecting.")
    return merged


def connect_workspaces(conn, google, github):
    # All link operations acquire the locks in the same provider order.
    _, google_linked = resolve(conn, google)
    owner, github_linked = resolve(conn, github)
    if github_linked and owner == google:
        return
    if google_linked or github_linked:
        raise HTTPException(409, "One of these accounts is already connected to another login.")
    rows = conn.execute(
        "SELECT subject, revision, history FROM user_workspaces WHERE subject IN (%s, %s) FOR UPDATE",
        (google, github),
    ).fetchall()
    histories = {subject: history for subject, _, history in rows}
    merged = merge_history(histories.get(google, {}), histories.get(github, {}))
    # Reject stale snapshots from either provider, even if their revisions happened to match.
    revision = max((rev for _, rev, _ in rows), default=0) + 1
    conn.execute(
        "INSERT INTO user_workspaces (subject, revision, history) VALUES (%s, %s, %s) "
        "ON CONFLICT (subject) DO UPDATE SET revision = EXCLUDED.revision, "
        "history = EXCLUDED.history, updated_at = now()",
        (google, revision, Jsonb(merged)),
    )
    conn.execute("INSERT INTO workspace_links (google_subject, github_subject) VALUES (%s, %s)", (google, github))
    conn.execute("DELETE FROM user_workspaces WHERE subject = %s", (github,))


def require_repo(request: Request, repo_id: int):
    with psycopg.connect(settings.database_url) as conn:
        owner, _ = resolve(conn, request.state.subject)
        found = conn.execute(
            "SELECT 1 FROM account_repos WHERE workspace = %s AND repo_id = %s", (owner, repo_id),
        ).fetchone()
    if not found:
        raise HTTPException(404, "Repository not found")
