import psycopg

from .config import settings
from .validation import canonical_url, parse_github_url


def enqueue(raw_url: str) -> int:
    owner, name = parse_github_url(raw_url)
    url = canonical_url(owner, name)
    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute(
            "SELECT id FROM jobs WHERE url = %s AND status IN ('queued', 'running') "
            "ORDER BY id DESC LIMIT 1",
            (url,),
        ).fetchone()
        if row:
            return row[0]
        return conn.execute(
            "INSERT INTO jobs (url) VALUES (%s) RETURNING id", (url,)
        ).fetchone()[0]