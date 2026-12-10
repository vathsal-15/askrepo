import re

import psycopg
from psycopg.rows import dict_row

from .config import settings

LEAD = re.compile(
    r"^\W*(?:(?:can|could|would) you )?(?:please )?(?:tell me |show me |find me )?"
    r"(?:who|whom|which (?:developers?|contributors?|authors?|people|persons?|engineers?|maintainers?))\b",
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


def is_who_question(question: str) -> bool:
    return bool(LEAD.match(question or ""))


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


def _find_people(conn: psycopg.Connection, repo_id: int, terms: list[str], limit: int = 5) -> list[dict]:
    conditions = ["c.repo_id = %s", "c.author_name NOT ILIKE '%%[bot]'"]
    params: list = [repo_id]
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
        ORDER BY n DESC, last_at DESC
        LIMIT %s
    )
    SELECT t.author_name, t.n, t.last_at,
        (SELECT m.sha FROM m WHERE m.author_name = t.author_name ORDER BY m.authored_at DESC LIMIT 1) AS sha,
        (SELECT m.message FROM m WHERE m.author_name = t.author_name ORDER BY m.authored_at DESC LIMIT 1) AS message
    FROM top t
    ORDER BY t.n DESC, t.last_at DESC
    """
    return conn.execute(sql, params).fetchall()


def who_answer(repo_id: int, question: str) -> dict:
    terms = keywords(question)
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        repo = conn.execute("SELECT * FROM repos WHERE id = %s", (repo_id,)).fetchone()
        rows = _find_people(conn, repo_id, terms)
    if not repo or not rows:
        return {"answer": NOT_FOUND, "grounded": False, "sources": [], "terms": terms}
    base = _repo_url(repo)
    subject = f"`{' '.join(terms)}`" if terms else "the whole repository"
    lines = [f"Based on the indexed commit history, the people who most often changed things matching {subject} are:"]
    sources = []
    for i, row in enumerate(rows, 1):
        plural = "" if row["n"] == 1 else "s"
        day = row["last_at"].date().isoformat() if row["last_at"] else "unknown date"
        lines.append(f"{i}. {row['author_name']}: {row['n']} commit{plural}, most recent on {day} [{i}]")
        title = (row["message"] or "").strip().splitlines()[0][:80] if (row["message"] or "").strip() else row["sha"][:7]
        sources.append({"n": i, "kind": "commit", "title": title, "url": f"{base}/commit/{row['sha']}"})
    lines.append("Counts come from the indexed commits only.")
    return {"answer": "\n".join(lines), "grounded": True, "sources": sources, "terms": terms}