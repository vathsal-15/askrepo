import os
import re
import subprocess
import time
from collections.abc import Callable

import psycopg

from .clone import CloneError
from .validation import canonical_url

MAX_FILES_PER_COMMIT = 200
MAX_DIFF_CHARS = 20000
LOG_TIMEOUT = 900

NOISE_SUFFIXES = (
    ".lock", ".min.js", ".min.css", ".map", ".svg", ".png", ".jpg", ".jpeg",
    ".gif", ".ico", ".pdf", ".zip", ".woff", ".woff2", ".ttf", ".eot",
    ".pyc", ".snap", ".ipynb",
)
LOCKFILES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "go.sum",
    "composer.lock", "cargo.lock", "poetry.lock", "uv.lock",
}
NOISE_DIRS = {"node_modules", "vendor", "dist", "build", ".next", "__pycache__", "coverage"}


def is_noise(path: str) -> bool:
    parts = path.lower().split("/")
    if parts[-1] in LOCKFILES or path.lower().endswith(NOISE_SUFFIXES):
        return True
    return any(p in NOISE_DIRS for p in parts[:-1])


def clean(text: str) -> str:
    return text.replace("\x00", "")


def parse_patch(patch: str) -> list[dict]:
    files = []
    for chunk in re.split(r"^diff --git ", patch, flags=re.M)[1:]:
        lines = chunk.split("\n")
        match = re.match(r"a/(.+) b/(.+)$", lines[0])
        path = match.group(2) if match else lines[0]
        change = "modified"
        previous_path = None
        start = None
        for i in range(1, len(lines)):
            line = lines[i]
            if line.startswith("@@"):
                start = i
                break
            if line.startswith("new file mode"):
                change = "added"
            elif line.startswith("deleted file mode"):
                change = "deleted"
            elif line.startswith("rename from "):
                previous_path = line[len("rename from "):]
            elif line.startswith("rename to "):
                change = "renamed"
                path = line[len("rename to "):]
            elif line.startswith("+++ b/"):
                path = line[len("+++ b/"):]
            elif line.startswith("--- a/") and change == "deleted":
                path = line[len("--- a/"):]
        if start is None and change == "modified":
            continue
        if is_noise(path):
            continue
        body = lines[start:] if start is not None else []
        files.append(
            {
                "path": clean(path),
                "previous_path": clean(previous_path) if previous_path else None,
                "change_type": change,
                "additions": sum(1 for l in body if l.startswith("+")),
                "deletions": sum(1 for l in body if l.startswith("-")),
                "diff": clean("\n".join(body).strip("\n")[:MAX_DIFF_CHARS]),
            }
        )
        if len(files) >= MAX_FILES_PER_COMMIT:
            break
    return files


def iter_records(repo_path: str):
    cmd = [
        "git",
        "-c", "core.hooksPath=/dev/null",
        "-c", "core.symlinks=false",
        "-c", "core.quotePath=false",
        "-c", "protocol.allow=never",
        "-c", "protocol.https.allow=always",
        "log", "HEAD", "-p", "-M", "--no-color", "--no-ext-diff", "--no-textconv",
        "--format=%x1e%H%x1f%an%x1f%ae%x1f%aI%x1f%B%x1f",
    ]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"}
    proc = subprocess.Popen(
        cmd, cwd=repo_path, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8", errors="replace", env=env,
    )
    start = time.monotonic()
    buf: list[str] = []
    for line in proc.stdout:
        if time.monotonic() - start > LOG_TIMEOUT:
            proc.kill()
            raise CloneError("reading history timed out")
        if line.startswith("\x1e"):
            if buf:
                yield "".join(buf)
            buf = [line[1:]]
        else:
            buf.append(line)
    if buf:
        yield "".join(buf)
    proc.wait()
    if proc.returncode != 0:
        raise CloneError("git log failed")


def ingest_commits(
    conn: psycopg.Connection, owner: str, name: str, info: dict,
    report: Callable[[int, int], None],
) -> dict:
    url = canonical_url(owner, name)
    existing = conn.execute("SELECT url FROM repos WHERE lower(url) = lower(%s) ORDER BY id LIMIT 1", (url,)).fetchone()
    if existing:
        url = existing[0]
    commits = 0
    files = 0
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO repos (owner, name, url, head_sha, default_branch)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (url) DO UPDATE
            SET head_sha = EXCLUDED.head_sha,
                default_branch = EXCLUDED.default_branch
            RETURNING id
            """,
            (owner, name, url, info["head_sha"], info["default_branch"]),
        )
        repo_id = cur.fetchone()[0]
        cur.execute("DELETE FROM commits WHERE repo_id = %s", (repo_id,))
        for record in iter_records(info["path"]):
            parts = record.split("\x1f", 5)
            if len(parts) != 6:
                continue
            sha, author, email, date, message, patch = parts
            cur.execute(
                """
                INSERT INTO commits
                  (repo_id, sha, author_name, author_email, authored_at, message)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (repo_id, sha) DO NOTHING
                RETURNING id
                """,
                (repo_id, sha.strip(), clean(author), clean(email), date, clean(message.strip())),
            )
            row = cur.fetchone()
            if row is None:
                continue
            commits += 1
            parsed = parse_patch(patch)
            if parsed:
                cur.executemany(
                    """
                    INSERT INTO commit_files
                      (commit_id, path, previous_path, change_type, additions, deletions, diff)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (row[0], f["path"], f["previous_path"], f["change_type"], f["additions"], f["deletions"], f["diff"])
                        for f in parsed
                    ],
                )
                files += len(parsed)
            report(commits, info['commit_count'])
    return {"repo_id": repo_id, "commits": commits, "files": files}