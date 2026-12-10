import hashlib
import re

import psycopg
from psycopg.types.json import Jsonb

from .config import settings

TTL_DAYS = 7
_ready = False


def _connect() -> psycopg.Connection:
    global _ready
    conn = psycopg.connect(settings.database_url)
    if not _ready:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS answer_cache ("
            "key text PRIMARY KEY, "
            "repo_id integer NOT NULL REFERENCES repos(id) ON DELETE CASCADE, "
            "response jsonb NOT NULL, "
            "created_at timestamptz NOT NULL DEFAULT now())"
        )
        conn.commit()
        _ready = True
    return conn


def make_key(repo_id: int, question: str, kinds: list[str] | None) -> str:
    norm = re.sub(r"\s+", " ", question.strip().lower()).rstrip("?!. ")
    raw = f"{repo_id}|{norm}|{','.join(sorted(kinds or []))}"
    return hashlib.sha256(raw.encode()).hexdigest()


def get(key: str) -> dict | None:
    try:
        with _connect() as conn:
            row = conn.execute(
                "SELECT response FROM answer_cache WHERE key = %s AND created_at > now() - make_interval(days => %s)",
                (key, TTL_DAYS),
            ).fetchone()
        return row[0] if row else None
    except psycopg.Error:
        return None


def put(key: str, repo_id: int, response: dict) -> None:
    try:
        with _connect() as conn:
            conn.execute(
                "INSERT INTO answer_cache (key, repo_id, response) VALUES (%s, %s, %s) "
                "ON CONFLICT (key) DO UPDATE SET response = EXCLUDED.response, created_at = now()",
                (key, repo_id, Jsonb(response)),
            )
    except psycopg.Error:
        pass