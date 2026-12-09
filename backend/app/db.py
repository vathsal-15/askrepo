import psycopg

from .config import settings


def check_database() -> dict:
    """Connect to Postgres and confirm the pgvector extension is installed."""
    try:
        with psycopg.connect(settings.database_url, connect_timeout=3) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.execute(
                    "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
                )
                row = cur.fetchone()
        return {"ok": True, "pgvector": row[0] if row else None, "error": None}
    except Exception as exc:
        return {"ok": False, "pgvector": None, "error": str(exc).strip()[:300]}