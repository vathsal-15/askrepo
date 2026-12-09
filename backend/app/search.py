import re

import psycopg
from psycopg.rows import dict_row

from .config import settings
from .embeddings import embed_query

RRF_K = 60
POOL = 40
COLUMNS = "id, kind, title, content, url, metadata"


def to_tsquery_text(query: str) -> str | None:
    terms = re.findall(r"[A-Za-z0-9]{2,}", query)
    return " | ".join(terms) if terms else None


def hybrid_search(
    repo_id: int, query: str, limit: int = 10, kinds: list[str] | None = None
) -> list[dict]:
    vector = str(embed_query(query))
    tsq = to_tsquery_text(query)
    kind_sql = " AND kind = ANY(%s)" if kinds else ""
    kind_args = [kinds] if kinds else []

    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        vector_rows = conn.execute(
            f"SELECT {COLUMNS} FROM chunks WHERE repo_id = %s{kind_sql} "
            "ORDER BY embedding <=> %s::vector LIMIT %s",
            [repo_id, *kind_args, vector, POOL],
        ).fetchall()
        text_rows = []
        if tsq:
            text_rows = conn.execute(
                f"SELECT {COLUMNS} FROM chunks WHERE repo_id = %s{kind_sql} "
                "AND tsv @@ to_tsquery('english', %s) "
                "ORDER BY ts_rank_cd(tsv, to_tsquery('english', %s)) DESC LIMIT %s",
                [repo_id, *kind_args, tsq, tsq, POOL],
            ).fetchall()

    fused: dict[int, dict] = {}
    for source, rows in (("vector", vector_rows), ("text", text_rows)):
        for rank, row in enumerate(rows, start=1):
            entry = fused.setdefault(row["id"], {**row, "score": 0.0, "sources": []})
            entry["score"] += 1.0 / (RRF_K + rank)
            entry["sources"].append(source)

    return sorted(fused.values(), key=lambda r: r["score"], reverse=True)[:limit]