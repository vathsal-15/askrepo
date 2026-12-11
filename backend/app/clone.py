import os
import subprocess
from pathlib import Path

from .validation import canonical_url

MAX_COMMITS = int(os.environ.get("ASKREPO_MAX_COMMITS", "5000"))
MAX_FILE_BYTES = 2 * 1024 * 1024
CLONE_TIMEOUT = 300
GIT_TIMEOUT = 60


class CloneError(Exception):
    pass


def run_git(args: list[str], cwd: Path | None = None, timeout: int = GIT_TIMEOUT) -> str:
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_LFS_SKIP_SMUDGE": "1",
    }
    cmd = [
        "git",
        "-c", "core.hooksPath=/dev/null",
        "-c", "core.symlinks=false",
        "-c", "protocol.allow=never",
        "-c", "protocol.https.allow=always",
        *args,
    ]
    try:
        result = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True,
            timeout=timeout, env=env, encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        raise CloneError("git command timed out")
    if result.returncode != 0:
        raise CloneError(friendly_error(result.stderr))
    return result.stdout.strip()


def clone_repo(owner: str, name: str, dest: Path) -> dict:
    run_git(
        [
            "clone", f"--filter=blob:limit={MAX_FILE_BYTES + 1}", "--no-checkout", "--no-tags", "--single-branch",
            f"--depth={MAX_COMMITS + 1}",
            canonical_url(owner, name) + ".git", str(dest),
        ],
        timeout=CLONE_TIMEOUT,
    )
    try:
        head_sha = run_git(["rev-parse", "--verify", "HEAD"], cwd=dest)
    except CloneError as exc:
        raise CloneError("Repository is empty. Push a commit before indexing.") from exc
    count = int(run_git(["rev-list", "--count", "HEAD"], cwd=dest))
    if count > MAX_COMMITS:
        raise CloneError(f"Repository history exceeds the {MAX_COMMITS}-commit limit")
    branch = run_git(["symbolic-ref", "--short", "HEAD"], cwd=dest)
    return {
        "path": str(dest),
        "head_sha": head_sha,
        "default_branch": branch,
        "commit_count": count,
    }

def friendly_error(stderr: str) -> str:
    text = stderr.strip()
    low = text.lower()
    if "could not read username" in low or "not found" in low:
        return "Repository not found or is private"
    lines = [l for l in text.splitlines() if l.strip()]
    return (lines[-1] if lines else "git failed")[:200]