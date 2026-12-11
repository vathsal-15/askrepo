import psycopg

from .config import settings
from .validation import canonical_url, parse_github_url

MAX_QUEUED = 20
INDEX_QUEUE_LOCK = 420011


class QueueFull(Exception):
    pass


def enqueue(raw_url: str) -> int:
    owner, name = parse_github_url(raw_url)
    url = canonical_url(owner, name)
    with psycopg.connect(settings.database_url) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (INDEX_QUEUE_LOCK,))
        row = conn.execute(
            "SELECT id FROM jobs WHERE lower(url) = lower(%s) AND status IN ('queued', 'running') "
            "ORDER BY id DESC LIMIT 1",
            (url,),
        ).fetchone()
        if row:
            return row[0]
        pending = conn.execute("SELECT count(*) FROM jobs WHERE status = 'queued'").fetchone()[0]
        if pending >= MAX_QUEUED:
            raise QueueFull("The indexing queue is full. Please try again later.")
        return conn.execute("INSERT INTO jobs (url) VALUES (%s) RETURNING id", (url,)).fetchone()[0]
