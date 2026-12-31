from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import os

import psycopg
from psycopg.rows import tuple_row
from psycopg_pool import ConnectionPool

from .config import settings

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


_pool: ConnectionPool | None = None


def pooling_enabled() -> bool:
    return _pool is not None


@contextmanager
def api_pool():
    """Only the API process pools short transactions. The worker keeps its session lock."""
    global _pool
    if not settings.db_pool_size:
        yield
        return
    with ConnectionPool(
        settings.database_url, min_size=1, max_size=settings.db_pool_size,
        timeout=5, max_waiting=64, max_idle=60, open=False,
        kwargs={"connect_timeout": 5}, check=ConnectionPool.check_connection,
    ) as pool:
        _pool = pool
        try:
            yield
        finally:
            _pool = None


@contextmanager
def connection(*, row_factory=tuple_row):
    pool = _pool
    if pool is None:
        with psycopg.connect(settings.database_url, row_factory=row_factory) as conn:
            yield conn
        return
    with pool.connection() as conn:
        conn.row_factory = row_factory
        try:
            yield conn
        finally:
            conn.row_factory = tuple_row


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
        if not applied:
            conn.execute(schema)
            conn.execute("INSERT INTO schema_versions (fingerprint) VALUES (%s)", (fingerprint,))
        if os.getenv("RENDER_EXTERNAL_HOSTNAME") == "askrepo-mt7q.onrender.com":
            remove_legacy_indexes(conn)


def remove_legacy_indexes(conn) -> None:
    # Only the two unassigned pre-account indexes on the original deployment.
    first_run = conn.execute(
        "INSERT INTO schema_versions (fingerprint) VALUES ('retire-legacy-indexes-v1') "
        "ON CONFLICT DO NOTHING RETURNING fingerprint"
    ).fetchone()
    if first_run:
        conn.execute(
            """
            DELETE FROM repos r
            WHERE lower(r.owner) = 'bonamukkala-bot'
              AND lower(r.name) IN ('recruitmate', 'atelier-furniture-shop')
              AND NOT EXISTS (
                SELECT 1 FROM jobs j JOIN workspace_jobs w ON w.job_id = j.id
                WHERE j.repo_id = r.id OR lower(j.url) = lower(r.url)
              )
            """
        )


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