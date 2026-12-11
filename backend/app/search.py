import re

import psycopg
from psycopg.rows import dict_row

from .config import settings
from .conversation import ChatTurn
from .embeddings import TEXT_SEARCH_ONLY, embed_query
from .filters import SearchFilters, path_pattern

RRF_K = 60
POOL = 40
COLUMNS = "id, kind, title, content, url, metadata"
REFERENCE = re.compile(r"\b(pull request|pr|issue)\s*#?\s*(\d{1,8})\b", re.I)
WORDS = re.compile(r"[\w./\\-]+")
QUOTED = re.compile(r'[\x60"]([^\x60"\n]+)[\x60"]')
LINE_REFERENCE = re.compile(r"\b(?:lines?\s+|L)(\d{1,6})\b", re.I)
LIKELY_PATH = re.compile(
    r"(?<![\w.])(?:[\w.-]+/)+[\w.-]+|"
    r"\b[\w.-]+\.(?:py|go|rs|rb|java|kt|cs|cpp|c|h|js|jsx|tsx?|sql|toml|ya?ml|jsonc?|md|ini|xml|sh|css|scss|html?|vue|svelte)\b",
    re.I,
)
INSTALL_QUESTION = re.compile(r"\binstall(?:ation|ing)?\b", re.I)
INSTALL_COMMAND = (
    r"\m(?:pip3? install|npm (?:install|ci)|yarn (?:install|add)|pnpm (?:install|add)|"
    r"uv (?:add|pip install)|cargo install|go install|make install|composer (?:install|require))\M"
)
HISTORY = re.compile(
    r"\b(?:commits?|history|introduced|renamed|last changed|what changed|"
    r"when (?:did|was|were)|why (?:did|was|were) [^?]*\b(?:change|changed|added|removed|deleted))\b",
    re.I,
)


def file_references(conn: psycopg.Connection, repo_id: int, query: str) -> list[str]:
    tokens = QUOTED.findall(query) + WORDS.findall(query)
    candidates = list(dict.fromkeys(
        token.replace("\\", "/").removeprefix("./").strip("/").rstrip(".,").lower()
        for token in tokens if len(token.rstrip(".")) > 1
    ))
    if not candidates:
        return []
    rows = conn.execute(
        """
        SELECT path FROM repo_files WHERE repo_id = %s AND (
            lower(path) = ANY(%s) OR lower(regexp_replace(path, '^.*/', '')) = ANY(%s)
        )
        UNION
        SELECT metadata->>'path' AS path FROM chunks
        WHERE repo_id = %s AND NOT EXISTS (SELECT 1 FROM repo_files WHERE repo_id = %s) AND (
            lower(metadata->>'path') = ANY(%s)
            OR lower(regexp_replace(metadata->>'path', '^.*/', '')) = ANY(%s)
        )
        ORDER BY path
        """,
        (repo_id, candidates, candidates, repo_id, repo_id, candidates, candidates),
    ).fetchall()
    paths = [row["path"] for row in rows]
    matches = []
    for candidate in candidates:
        exact = [path for path in paths if path.lower() == candidate]
        if exact:
            matches.extend(exact)
        elif "/" not in candidate:
            matches.extend(path for path in paths if path.rsplit("/", 1)[-1].lower() == candidate)
    return list(dict.fromkeys(matches))[:6]


def to_tsquery_text(query: str) -> str | None:
    terms = re.findall(r"[A-Za-z0-9]{2,}", query)
    return " | ".join(dict.fromkeys(t.lower() for t in terms)) if terms else None


def search_conditions(repo_id: int, kinds: list[str] | None, filters: SearchFilters, paths: list[str]):
    conditions = ["repo_id = %s"]
    args = [repo_id]
    if kinds:
        conditions.append("kind = ANY(%s)")
        args.append(kinds)
    if filters.author:
        conditions.append("lower(metadata->>'author') = lower(%s)")
        args.append(filters.author)
    if filters.since:
        conditions.append("left(metadata->>'date', 10) >= %s")
        args.append(filters.since.isoformat())
    if filters.until:
        conditions.append("left(metadata->>'date', 10) <= %s")
        args.append(filters.until.isoformat())
    if filters.path:
        conditions.append("""
            (metadata->>'path' = %s OR metadata->>'path' LIKE %s OR (
                kind = 'commit' AND EXISTS (
                    SELECT 1 FROM commits c JOIN commit_files f ON f.commit_id = c.id
                    WHERE c.repo_id = chunks.repo_id AND c.sha = chunks.ref_key
                      AND (f.path = %s OR f.path LIKE %s OR f.previous_path = %s OR f.previous_path LIKE %s)
                )
            ))
        """)
        pattern = path_pattern(filters.path)
        args.extend([filters.path, pattern] * 3)
    if paths:
        conditions.append("""
            (metadata->>'path' = ANY(%s) OR (
                kind = 'commit' AND EXISTS (
                    SELECT 1 FROM commits c JOIN commit_files f ON f.commit_id = c.id
                    WHERE c.repo_id = chunks.repo_id AND c.sha = chunks.ref_key
                      AND (f.path = ANY(%s) OR f.previous_path = ANY(%s))
                )
            ))
        """)
        args.extend([paths, paths, paths])
    return " AND ".join(conditions), args


def hybrid_search(
    repo_id: int,
    query: str,
    limit: int = 10,
    kinds: list[str] | None = None,
    filters: SearchFilters | None = None,
    include_overview: bool = False,
    previous: ChatTurn | None = None,
    pinned_paths: list[str] | None = None,
) -> list[dict]:
    filters = filters or SearchFilters()
    references = [(kind.lower(), number) for kind, number in REFERENCE.findall(query)][:6]
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        paths = file_references(conn, repo_id, query)
        history = HISTORY.search(query)
        explicit_file = bool(paths or filters.path or LIKELY_PATH.search(query))
        if not paths and not filters.path and not history and not references and explicit_file:
            return []

        use_previous = previous is not None and not references and not explicit_file and not include_overview
        topic = query
        if use_previous and previous is not None:
            if previous.sources:
                paths = [
                    row["path"] for row in conn.execute(
                        "SELECT DISTINCT metadata->>'path' AS path FROM chunks "
                        "WHERE repo_id = %s AND url = ANY(%s) AND metadata->>'path' IS NOT NULL",
                        (repo_id, previous.sources),
                    ).fetchall()
                ]
            paths = paths or file_references(conn, repo_id, previous.question)
            topic = f"{query}\nEarlier topic: {previous.question}"
        scoped = bool(paths or filters.path)
        tsq = to_tsquery_text(topic)
        vector = None if TEXT_SEARCH_ONLY else str(embed_query(topic))
        if scoped and not kinds and not history and not (
            references or filters.author or filters.since or filters.until
        ):
            kinds = ["code", "doc"]
        where, args = search_conditions(repo_id, kinds, filters, paths)
        # The vector index can miss file-scoped rows when other files dominate the candidate pool.
        distance = "(embedding <=> %s::vector) + 0" if scoped else "embedding <=> %s::vector"
        vector_rows = conn.execute(
            f"SELECT {COLUMNS} FROM chunks WHERE {where} AND embedding IS NOT NULL "
            f"ORDER BY {distance} LIMIT %s",
            [*args, vector, POOL],
        ).fetchall() if vector is not None else []

        file_embedding = "" if TEXT_SEARCH_ONLY else " AND embedding IS NOT NULL"
        exact_rows = []
        if use_previous and previous is not None and previous.sources:
            exact_rows = conn.execute(
                f"SELECT {COLUMNS} FROM chunks WHERE {where} AND url = ANY(%s) ORDER BY id LIMIT 6",
                [*args, previous.sources],
            ).fetchall()
        if pinned_paths and not explicit_file and not paths and not references and not history:
            exact_rows.extend(conn.execute(
                f"SELECT DISTINCT ON (metadata->>'path') {COLUMNS} FROM chunks WHERE {where} "
                f"AND kind IN ('code', 'doc') AND metadata->>'path' = ANY(%s){file_embedding} "
                "ORDER BY metadata->>'path', embedding <=> %s::vector, id",
                [*args, pinned_paths, vector],
            ).fetchall())
        if not history and not references:
            symbols = list(dict.fromkeys(
                token.strip(".").lower() for token in WORDS.findall(query)
                if "_" in token or "." in token.strip(".")
            ))
            if symbols:
                exact_rows.extend(conn.execute(
                    f"SELECT {COLUMNS} FROM chunks WHERE {where} AND kind = 'code' "
                    "AND lower(metadata->>'symbol') = ANY(%s) ORDER BY id LIMIT %s",
                    [*args, symbols, limit],
                ).fetchall())
        if include_overview and not scoped and not kinds and not filters.values() and INSTALL_QUESTION.search(query):
            exact_rows.extend(conn.execute(
                f"SELECT {COLUMNS} FROM chunks WHERE repo_id = %s AND kind = 'doc' "
                "AND content ~* %s ORDER BY id LIMIT 3",
                (repo_id, INSTALL_COMMAND),
            ).fetchall())
        for name, number in references:
            kind = "issue" if name == "issue" else "pr"
            exact_rows.extend(conn.execute(
                f"SELECT {COLUMNS} FROM chunks WHERE {where} AND kind = %s AND ref_key = %s",
                [*args, kind, number],
            ).fetchall())
        line = LINE_REFERENCE.search(query) if scoped else None
        if line:
            exact_rows.extend(conn.execute(
                f"SELECT {COLUMNS} FROM chunks WHERE {where} AND kind IN ('code', 'doc') "
                "AND %s BETWEEN (metadata->>'start_line')::int AND (metadata->>'end_line')::int "
                "ORDER BY id LIMIT %s",
                [*args, int(line.group(1)), limit],
            ).fetchall())
        if len(paths) > 1:
            exact_rows.extend(conn.execute(
                f"SELECT DISTINCT ON (metadata->>'path') {COLUMNS} FROM chunks "
                f"WHERE {where} AND metadata->>'path' = ANY(%s){file_embedding} "
                "ORDER BY metadata->>'path', embedding <=> %s::vector, id",
                [*args, paths, vector],
            ).fetchall())

        text_rows = []
        if tsq:
            text_rows = conn.execute(
                f"SELECT {COLUMNS} FROM chunks WHERE {where} "
                "AND tsv @@ to_tsquery('english', %s) "
                "ORDER BY ts_rank_cd(tsv, to_tsquery('english', %s)) DESC, id LIMIT %s",
                [*args, tsq, tsq, POOL],
            ).fetchall()
        overview = []
        if include_overview and not scoped and not kinds and not filters.values():
            overview = conn.execute(
                f"SELECT {COLUMNS} FROM chunks WHERE repo_id = %s AND ("
                "kind = 'overview' OR (kind = 'doc' AND metadata->>'path' ILIKE 'readme%%' "
                "AND position('/' in metadata->>'path') = 0 AND ref_key ~ '(#[0-1]|:lines:[0-1])$')) "
                "ORDER BY (kind = 'overview') DESC, ref_key LIMIT 3",
                (repo_id,),
            ).fetchall()

    fused: dict[int, dict] = {}
    for source, rows in (("vector", vector_rows), ("text", text_rows), ("exact", exact_rows)):
        for rank, row in enumerate(rows, start=1):
            entry = fused.setdefault(row["id"], {**row, "score": 0.0, "sources": []})
            if source not in entry["sources"]:
                entry["score"] += 0.1 if source == "exact" else 1.0 / (RRF_K + rank)
                entry["sources"].append(source)

    terms = set(tsq.split(" | ")) if tsq else set()
    for row in fused.values():
        title = set(re.findall(r"[A-Za-z0-9]{2,}", (row["title"] or "").lower()))
        if terms:
            row["score"] += 0.005 * len(title & terms) / len(terms)
        if row["kind"] == "code":
            symbol = (row["metadata"].get("symbol") or "").lower().split(".")[-1]
            if symbol and re.search(r"(?<!\w)" + re.escape(symbol) + r"(?!\w)", query.lower()):
                row["score"] += 0.012

    ranked = sorted(fused.values(), key=lambda row: (-row["score"], row["id"]))[:limit]
    seen = {row["id"] for row in ranked}
    return ranked + [row for row in overview if row["id"] not in seen]
