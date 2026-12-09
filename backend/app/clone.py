import os
import shutil
import subprocess
from pathlib import Path

from .validation import canonical_url

CLONE_ROOT = Path("/tmp/askrepo_clones")
MAX_COMMITS = 5000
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


def clone_repo(owner: str, name: str) -> dict:
    dest = CLONE_ROOT / f"{owner}__{name}"
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    CLONE_ROOT.mkdir(parents=True, exist_ok=True)
    try:
        run_git(
            [
                "clone", "--filter=blob:none", "--no-checkout",
                "--no-tags", "--single-branch",
                canonical_url(owner, name) + ".git", str(dest),
            ],
            timeout=CLONE_TIMEOUT,
        )
        count = int(run_git(["rev-list", "--count", "HEAD"], cwd=dest))
        if count > MAX_COMMITS:
            raise CloneError(f"Repository has {count} commits, limit is {MAX_COMMITS}")
        head_sha = run_git(["rev-parse", "HEAD"], cwd=dest)
        branch = run_git(["symbolic-ref", "--short", "HEAD"], cwd=dest)
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)
        raise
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