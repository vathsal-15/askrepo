import hashlib
import json

import psycopg
from psycopg.types.json import Jsonb

from .config import settings
from .filters import SearchFilters

TTL_DAYS = 7


def make_key(
    repo_id: int, revision: int, question: str, kinds: list[str] | None, filters: SearchFilters
) -> str:
    data = ["conversation-2", repo_id, revision, question.strip(), sorted(set(kinds or [])), filters.values()]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def get(key: str) -> dict | None:
    try:
        with psycopg.connect(settings.database_url) as conn:
            row = conn.execute(
                "SELECT response FROM answer_cache WHERE key = %s "
                "AND created_at > now() - make_interval(days => %s)",
                (key, TTL_DAYS),
            ).fetchone()
        return row[0] if row else None
    except psycopg.Error:
        return None


def put(key: str, repo_id: int, response: dict) -> None:
    try:
        with psycopg.connect(settings.database_url) as conn:
            conn.execute(
                "INSERT INTO answer_cache (key, repo_id, response) VALUES (%s, %s, %s) "
                "ON CONFLICT (key) DO UPDATE SET response = EXCLUDED.response, created_at = now()",
                (key, repo_id, Jsonb(response)),
            )
            conn.execute(
                "DELETE FROM answer_cache WHERE key IN (SELECT key FROM answer_cache "
                "WHERE created_at < now() - make_interval(days => %s) LIMIT 100)",
                (TTL_DAYS,),
            )
    except psycopg.Error:
        pass
