import json
import urllib.error
import urllib.request

import psycopg

from .config import settings
from .validation import canonical_url

API = "https://api.github.com"
PER_PAGE = 100
MAX_PAGES = 5
MAX_BODY = 5000


class GitHubError(Exception):
    pass


def clean(text) -> str | None:
    if text is None:
        return None
    return text.replace("\x00", "")[:MAX_BODY]


def api_get(path: str) -> list[dict]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "askrepo",
    }
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    req = urllib.request.Request(API + path, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            raise GitHubError("GitHub rate limit reached. Add GITHUB_TOKEN to .env or wait.")
        if exc.code == 404:
            raise GitHubError("Repository not found on GitHub")
        raise GitHubError(f"GitHub API error {exc.code}")
    except urllib.error.URLError:
        raise GitHubError("Could not reach GitHub")


def fetch_all(path: str) -> list[dict]:
    items: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        batch = api_get(f"{path}?state=all&per_page={PER_PAGE}&page={page}")
        items.extend(batch)
        if len(batch) < PER_PAGE:
            break
    return items


def ingest_prs_and_issues(owner: str, name: str) -> dict:
    url = canonical_url(owner, name)
    pulls = fetch_all(f"/repos/{owner}/{name}/pulls")
    raw_issues = fetch_all(f"/repos/{owner}/{name}/issues")
    issues = [i for i in raw_issues if "pull_request" not in i]
    with psycopg.connect(settings.database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM repos WHERE url = %s", (url,))
            row = cur.fetchone()
            if row is None:
                raise GitHubError("Repository has not been ingested yet")
            repo_id = row[0]
            cur.executemany(
                """
                INSERT INTO pull_requests
                  (repo_id, number, title, body, state, author, created_at, merged_at, url)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (repo_id, number) DO UPDATE SET
                  title = EXCLUDED.title, body = EXCLUDED.body, state = EXCLUDED.state,
                  merged_at = EXCLUDED.merged_at
                """,
                [
                    (
                        repo_id, p["number"], clean(p["title"]), clean(p.get("body")),
                        p["state"], (p.get("user") or {}).get("login"),
                        p["created_at"], p.get("merged_at"), p["html_url"],
                    )
                    for p in pulls
                ],
            )
            cur.executemany(
                """
                INSERT INTO issues
                  (repo_id, number, title, body, state, author, created_at, url)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (repo_id, number) DO UPDATE SET
                  title = EXCLUDED.title, body = EXCLUDED.body, state = EXCLUDED.state
                """,
                [
                    (
                        repo_id, i["number"], clean(i["title"]), clean(i.get("body")),
                        i["state"], (i.get("user") or {}).get("login"),
                        i["created_at"], i["html_url"],
                    )
                    for i in issues
                ],
            )
    return {"repo_id": repo_id, "pull_requests": len(pulls), "issues": len(issues)}