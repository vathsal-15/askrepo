import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import psycopg

from .config import settings

API = "https://api.github.com"
PER_PAGE = 100
MAX_PAGES = 5
MAX_BODY = 5000
COMMENT_THREADS = 16


class GitHubError(Exception):
    pass


def clean(text: str | None) -> str | None:
    return text.replace("\x00", "")[:MAX_BODY] if text is not None else None


def api_get(path: str) -> list[dict] | dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "askrepo",
    }
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    req = urllib.request.Request(API + path, headers=headers)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429):
                raise GitHubError("GitHub API access was limited. Retry later or check the configured GitHub token.") from exc
            if exc.code == 404:
                raise GitHubError("Repository not found on GitHub or is private") from exc
            if exc.code == 401:
                raise GitHubError("The configured GitHub token was rejected") from exc
            if exc.code < 500 or attempt == 2:
                raise GitHubError(f"GitHub API returned HTTP {exc.code}") from exc
        except (OSError, ValueError) as exc:
            if attempt == 2:
                raise GitHubError("Could not read data from GitHub") from exc
        time.sleep(2 ** attempt)
    raise GitHubError("GitHub is temporarily unavailable")


def fetch_all(path: str) -> list[dict]:
    items = []
    for page in range(1, MAX_PAGES + 1):
        batch = api_get(f"{path}?state=all&per_page={PER_PAGE}&page={page}")
        items.extend(batch)
        if len(batch) < PER_PAGE:
            break
    return items


def fetch_discussions(
    owner: str, name: str, report: Callable[[int, str], None],
) -> tuple[list[dict], list[dict], int]:
    path = f"/repos/{owner}/{name}"
    pulls = fetch_all(f"{path}/pulls")
    report(22, "Fetching issues")
    raw_issues = fetch_all(f"{path}/issues")
    report(27, "Reading discussion comments")
    issues = [issue for issue in raw_issues if "pull_request" not in issue]
    recent = sorted(raw_issues, key=lambda item: item.get("updated_at") or "", reverse=True)
    targets = [item for item in recent if item.get("comments", 0) > 0][:COMMENT_THREADS]
    pulls_by_number = {pull["number"]: pull for pull in pulls}

    def comments(item: dict) -> str | None:
        try:
            rows = api_get(f"{path}/issues/{item['number']}/comments?per_page=4")
        except GitHubError:
            return None
        lines = []
        for row in rows:
            author = (row.get("user") or {}).get("login", "Unknown")
            body = clean(row.get("body")) or ""
            if body.strip():
                lines.append(f"{author}: {body[:350]}")
        return "\n".join(lines)

    unavailable = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        for item, result in zip(targets, pool.map(comments, targets)):
            if result is None:
                unavailable += 1
                continue
            destination = pulls_by_number.get(item["number"], item)
            destination["indexed_comments"] = result
    return pulls, issues, unavailable


def save_discussions(conn: psycopg.Connection, repo_id: int, pulls: list[dict], issues: list[dict]) -> None:
    with conn.cursor() as cur:
        cur.execute("DELETE FROM pull_requests WHERE repo_id = %s", (repo_id,))
        cur.execute("DELETE FROM issues WHERE repo_id = %s", (repo_id,))
        cur.executemany(
            """
            INSERT INTO pull_requests
              (repo_id, number, title, body, state, author, created_at, merged_at, url, comments)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (
                    repo_id, p["number"], clean(p["title"]), clean(p.get("body")),
                    p["state"], (p.get("user") or {}).get("login"), p["created_at"],
                    p.get("merged_at"), p["html_url"], p.get("indexed_comments"),
                )
                for p in pulls
            ],
        )
        cur.executemany(
            """
            INSERT INTO issues
              (repo_id, number, title, body, state, author, created_at, url, comments)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (
                    repo_id, i["number"], clean(i["title"]), clean(i.get("body")),
                    i["state"], (i.get("user") or {}).get("login"), i["created_at"],
                    i["html_url"], i.get("indexed_comments"),
                )
                for i in issues
            ],
        )
