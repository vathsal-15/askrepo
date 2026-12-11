import re
from functools import lru_cache
from urllib.parse import quote

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, field_validator

from .config import settings
from .github_api import GitHubError, api_get
from .rate_limit import limit_questions

router = APIRouter(prefix="/repos/{repo_id}", dependencies=[Depends(limit_questions)])
FULL_SHA = re.compile(r"[a-fA-F0-9]{40}")
REF = re.compile(r"[A-Za-z0-9_./-]{1,128}")
PATCH_LIMIT = 4000
FILE_LIMIT = 300


class VersionPair(BaseModel):
    base: str = Field(max_length=128)
    head: str = Field(max_length=128)

    @field_validator("base", "head")
    @classmethod
    def validate_ref(cls, value: str) -> str:
        value = value.strip()
        if not REF.fullmatch(value) or ".." in value or any(part in ("", ".") for part in value.split("/")):
            raise ValueError("Enter a commit SHA, branch, or release tag.")
        return value


def repository(repo_id: int) -> dict:
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT owner, name, url, head_sha, default_branch FROM repos WHERE id = %s",
            (repo_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Repository not found.")
    return row


def github_repo(repo: dict) -> str:
    return f"/repos/{quote(repo['owner'], safe='')}/{quote(repo['name'], safe='')}"


def github_json(path: str) -> dict:
    try:
        response = api_get(path)
    except GitHubError as exc:
        raise HTTPException(502, str(exc)) from exc
    if not isinstance(response, dict):
        raise HTTPException(502, "GitHub returned an unexpected response.")
    return response


def resolve_commit(remote: str, ref: str) -> str:
    if FULL_SHA.fullmatch(ref):
        return ref.lower()
    sha = github_json(f"{remote}/commits/{quote(ref, safe='')}").get("sha", "")
    if not FULL_SHA.fullmatch(sha):
        raise HTTPException(502, "GitHub did not return a commit for that version.")
    return sha


@lru_cache(maxsize=24)
def github_comparison(remote: str, base: str, head: str) -> dict:
    if base == head:
        return {"files": [], "status": "identical", "ahead_by": 0, "behind_by": 0}
    result = github_json(f"{remote}/compare/{base}...{head}")
    files = result.get("files") or []
    return {
        "status": result.get("status"),
        "ahead_by": result.get("ahead_by", 0),
        "behind_by": result.get("behind_by", 0),
        "files": [
            {
                "path": row["filename"],
                "previous_path": row.get("previous_filename"),
                "status": row["status"],
                "additions": row.get("additions", 0),
                "deletions": row.get("deletions", 0),
                "patch": (row.get("patch") or "").replace("\0", "")[:PATCH_LIMIT],
            }
            for row in files[:FILE_LIMIT]
        ],
    }


def comparison(repo_id: int, versions: VersionPair) -> dict:
    repo = repository(repo_id)
    remote = github_repo(repo)
    base = resolve_commit(remote, versions.base)
    head = resolve_commit(remote, versions.head)
    return {
        **github_comparison(remote, base, head),
        "base": base,
        "head": head,
        "url": f"{repo['url']}/compare/{base}...{head}",
    }


def comparison_sources(diff: dict, question: str, limit: int, path: str | None = None) -> list[dict]:
    terms = set(re.findall(r"[\w.-]{3,}", question.casefold()))
    terms -= {"what", "which", "changed", "changes", "between", "these", "versions", "this", "that", "with", "the", "how"}
    files = diff["files"]
    if path:
        files = [
            item for item in files
            if any(name == path or name.startswith(path + "/") for name in (item["path"], item["previous_path"] or ""))
        ]

    def relevance(item: dict) -> tuple[int, bool]:
        name = (item["path"] + " " + (item["previous_path"] or "")).casefold()
        patch = item["patch"].casefold()
        return sum(4 * (term in name) + (term in patch) for term in terms), bool(patch)

    return [
        {
            "kind": "diff",
            "title": item["path"],
            "content": (
                f"{item['status']}: {item['path']} (+{item['additions']} -{item['deletions']}).\n"
                + (f"Previous path: {item['previous_path']}\n" if item["previous_path"] else "")
                + (item["patch"] or "GitHub did not provide a text patch for this file.")
            ),
            "metadata": {},
            "url": diff["url"],
            "preview": {
                "kind": "diff", "title": item["path"], "path": item["path"], "language": "diff",
                "start_line": None, "end_line": None, "content": item["patch"],
            } if item["patch"] else None,
        }
        for item in sorted(files, key=relevance, reverse=True)[:limit]
    ]


@router.get("/versions")
def versions(repo_id: int) -> list[dict]:
    repository(repo_id)
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        return conn.execute(
            "SELECT sha, split_part(coalesce(message, ''), chr(10), 1) AS message, authored_at "
            "FROM commits WHERE repo_id = %s ORDER BY authored_at DESC NULLS LAST, id DESC LIMIT 60",
            (repo_id,),
        ).fetchall()


@router.get("/releases")
def releases(repo_id: int) -> list[dict]:
    remote = github_repo(repository(repo_id))
    try:
        rows = api_get(f"{remote}/releases?per_page=20")
    except GitHubError as exc:
        raise HTTPException(502, str(exc)) from exc
    if not isinstance(rows, list):
        raise HTTPException(502, "GitHub returned an unexpected response.")
    return [
        {"tag": row["tag_name"], "name": row.get("name") or row["tag_name"]}
        for row in rows if row.get("tag_name") and not row.get("draft")
    ]


@router.get("/compare")
def compare(repo_id: int, pair: VersionPair = Query()) -> dict:
    result = comparison(repo_id, pair)
    return {
        **result,
        "files": [
            {**{key: value for key, value in row.items() if key != "patch"}, "has_patch": bool(row["patch"])}
            for row in result["files"]
        ],
        "file_limit_reached": len(result["files"]) >= FILE_LIMIT,
    }


@router.get("/freshness")
def freshness(repo_id: int) -> dict:
    repo = repository(repo_id)
    remote = github_repo(repo)
    branch = github_json(remote).get("default_branch")
    if not branch:
        raise HTTPException(502, "GitHub did not return a default branch.")
    latest_sha = resolve_commit(remote, branch)
    return {
        "branch": branch,
        "latest_sha": latest_sha,
        "indexed_sha": repo["head_sha"],
        "up_to_date": latest_sha == repo["head_sha"] and branch == repo["default_branch"],
    }
