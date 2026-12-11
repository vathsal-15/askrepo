import re

import psycopg
from psycopg.rows import dict_row

from .config import settings
from .filters import SearchFilters, path_pattern

LEAD = re.compile(
    r"^\W*(?:(?:can|could|would) you )?(?:please )?(?:tell me |show me |find me )?"
    r"(?:who|whom|which (?:developers?|contributors?|authors?|people|persons?|engineers?|maintainers?))\b",
    re.I,
)

CONTRIBUTION = re.compile(
    r"^(?:(?:(?:has|have|had)\s+)?"
    r"(?:knows?|understands?|writes?|wrote|written|made|makes?|built|builds?|"
    r"creat(?:e[sd]?)|chang(?:e[sd]?)|touch(?:es|ed)?|implement(?:s|ed)?|add(?:s|ed)?|"
    r"fix(?:es|ed)?|modif(?:y|ies|ied)|maintain(?:s|ed)?|work(?:s|ed)?|contribut(?:e[sd]?)|"
    r"commit(?:s|ted)?|own(?:s|ed)?|updat(?:e[sd]?)|develop(?:s|ed)?|design(?:s|ed)?|"
    r"review(?:s|ed)?|approv(?:e[sd]?)|merg(?:e[sd]?))\b|"
    r"(?:is|are|was|were)\s+(?:working|contributing|maintaining|writing|building|developing|owning)\b|"
    r"(?:is|are|was|were)\s+(?:(?:the|a|an|our|main|primary|top|repo(?:sitory)?|project)\s+)*"
    r"(?:authors?|owners?|maintainers?|contributors?|experts?|responsible)\b|"
    r"(?:is|are)\s+the\s+(?:best|right)\s+(?:person|people|developers?)\s+to\s+(?:ask|contact)\b|"
    r"(?:can|could|should)\s+(?:help|review|explain)\b)",
    re.I,
)

STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "at", "for", "with", "about", "from", "by",
    "is", "are", "was", "were", "be", "been", "has", "have", "had", "did", "does", "do", "this", "that",
    "these", "those", "it", "its", "knows", "know", "knew", "wrote", "write", "written", "made", "make",
    "created", "create", "built", "build", "maintains", "maintain", "maintained", "owns", "own", "worked",
    "work", "works", "working", "changed", "change", "changes", "modified", "touched", "fixed", "fix",
    "added", "add", "implemented", "implement", "contributed", "contribute", "contributes", "contributor",
    "contributors", "expert", "experts", "best", "most", "main", "mainly", "top", "familiar", "understands",
    "understand", "code", "part", "parts", "module", "modules", "file", "files", "function", "functions",
    "class", "classes", "method", "methods", "system", "project", "repo", "repository", "codebase", "thing",
    "things", "anything", "everything", "stuff", "related", "regarding", "around", "please", "often", "more",
    "lot", "really", "person", "people", "developer", "developers", "author", "authors", "responsible",
    "owner", "owners", "maintainer", "maintainers", "who",
}

NOT_FOUND = "I couldn't find anyone in the indexed commit history who touched that."


def is_contributor_question(question: str) -> bool:
    lead = LEAD.match(question)
    return bool(lead and CONTRIBUTION.match(question[lead.end():].lstrip()))


def keywords(question: str) -> list[str]:
    rest = LEAD.sub(" ", question or "", count=1)
    found: list[str] = []
    for token in re.findall(r"[A-Za-z0-9_./-]+", rest):
        token = token.strip("./-")
        if len(token) < 2 or token.lower() in STOPWORDS:
            continue
        if token.lower() not in {t.lower() for t in found}:
            found.append(token)
    return found[:4]


def _like(term: str) -> str:
    return "%" + re.sub(r"([\\%_])", r"\\\1", term) + "%"


def _repo_url(repo: dict) -> str:
    if repo.get("url"):
        return repo["url"].rstrip("/").removesuffix(".git")
    return f"https://github.com/{repo['owner']}/{repo['name']}"


def _find_people(
    conn: psycopg.Connection, repo_id: int, terms: list[str], filters: SearchFilters, limit: int = 5
) -> list[dict]:
    conditions = ["c.repo_id = %s", "c.author_name NOT ILIKE '%%[bot]'"]
    params: list = [repo_id]
    if filters.path:
        conditions.append(
            "EXISTS (SELECT 1 FROM commit_files f WHERE f.commit_id = c.id "
            "AND (f.path = %s OR f.path LIKE %s OR f.previous_path = %s OR f.previous_path LIKE %s))"
        )
        pattern = path_pattern(filters.path)
        params.extend([filters.path, pattern, filters.path, pattern])
    if filters.author:
        conditions.append("lower(c.author_name) = lower(%s)")
        params.append(filters.author)
    if filters.since:
        conditions.append("(c.authored_at AT TIME ZONE 'UTC')::date >= %s")
        params.append(filters.since)
    if filters.until:
        conditions.append("(c.authored_at AT TIME ZONE 'UTC')::date <= %s")
        params.append(filters.until)
    for term in terms:
        conditions.append(
            "(c.message ILIKE %s OR EXISTS ("
            "SELECT 1 FROM commit_files f WHERE f.commit_id = c.id AND f.path ILIKE %s))"
        )
        params += [_like(term), _like(term)]
    params.append(limit)
    sql = f"""
    WITH m AS (
        SELECT c.sha, c.author_name, c.authored_at, c.message
        FROM commits c
        WHERE {" AND ".join(conditions)}
    ), top AS (
        SELECT author_name, count(*) AS n, max(authored_at) AS last_at
        FROM m GROUP BY author_name
        ORDER BY n DESC, last_at DESC NULLS LAST, author_name
        LIMIT %s
    )
    SELECT t.author_name, t.n, t.last_at,
        (SELECT m.sha FROM m WHERE m.author_name = t.author_name ORDER BY m.authored_at DESC NULLS LAST, m.sha LIMIT 1) AS sha,
        (SELECT m.message FROM m WHERE m.author_name = t.author_name ORDER BY m.authored_at DESC NULLS LAST, m.sha LIMIT 1) AS message
    FROM top t
    ORDER BY t.n DESC, t.last_at DESC NULLS LAST, t.author_name
    """
    return conn.execute(sql, params).fetchall()


def who_answer(repo_id: int, question: str, filters: SearchFilters) -> dict:
    terms = keywords(question)
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        repo = conn.execute("SELECT * FROM repos WHERE id = %s", (repo_id,)).fetchone()
        explicit_path = next((term for term in terms if "/" in term or "." in term), None)
        if explicit_path and not filters.path:
            filters = filters.model_copy(update={"path": explicit_path})
            terms.remove(explicit_path)
        rows = _find_people(conn, repo_id, terms, filters)
    if not repo or not rows:
        return {"answer": NOT_FOUND, "grounded": False, "sources": [], "terms": terms}
    base = _repo_url(repo)
    subject = filters.path or " ".join(terms) or "the whole repository"
    lines = [f"Top contributors for {subject} based on indexed commits.", ""]
    sources = []
    for i, row in enumerate(rows, 1):
        plural = "" if row["n"] == 1 else "s"
        day = row["last_at"].date().isoformat() if row["last_at"] else "unknown date"
        lines.append(f"{i}. {row['author_name']}: **{row['n']} commit{plural}**, most recent on {day} [{i}]")
        title = (row["message"] or "").strip().splitlines()[0][:80] if (row["message"] or "").strip() else row["sha"][:7]
        sources.append({"n": i, "kind": "commit", "title": title, "url": f"{base}/commit/{row['sha']}"})
    lines.extend(["", "Counts come from the indexed commits only."])
    return {"answer": "\n".join(lines), "grounded": True, "sources": sources, "terms": terms}