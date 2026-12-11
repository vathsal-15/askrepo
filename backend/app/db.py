from hashlib import sha256
from pathlib import Path

import psycopg

from .config import settings

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


def migrate() -> None:
    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    fingerprint = sha256(schema.encode()).hexdigest()
    with psycopg.connect(settings.database_url, connect_timeout=5) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(420010)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_versions (fingerprint text PRIMARY KEY)"
        )
        applied = conn.execute(
            "SELECT 1 FROM schema_versions WHERE fingerprint = %s", (fingerprint,),
        ).fetchone()
        if applied:
            return
        conn.execute(schema)
        conn.execute("INSERT INTO schema_versions (fingerprint) VALUES (%s)", (fingerprint,))


def check_database() -> dict:
    try:
        with psycopg.connect(settings.database_url, connect_timeout=3) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.execute(
                    "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
                )
                row = cur.fetchone()
        return {"ok": row is not None, "pgvector": row[0] if row else None, "error": None if row else "pgvector is unavailable"}
    except psycopg.Error:
        return {"ok": False, "pgvector": None, "error": "The database is unavailable"}