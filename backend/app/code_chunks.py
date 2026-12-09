import os
import subprocess

from .clone import CloneError
from .code_parser import LANG_BY_EXT, extract_units
from .ingest import is_noise
from .validation import canonical_url

MAX_FILE_BYTES = 200_000
MAX_CODE_FILES = 1500
MAX_CODE_CHUNKS = 6000
STORE_LIMIT = 4000
PREFETCH_BATCH = 300


def git_bytes(args: list[str], cwd: str, data: bytes | None = None, timeout: int = 300) -> bytes:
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
            cmd, cwd=cwd, input=data, capture_output=True, timeout=timeout, env=env
        )
    except subprocess.TimeoutExpired:
        raise CloneError("git command timed out")
    if result.returncode != 0:
        raise CloneError(result.stderr.decode("utf-8", errors="replace").strip()[:300])
    return result.stdout


def ext_of(path: str) -> str:
    dot = path.rfind(".")
    return path[dot:].lower() if dot != -1 else ""


def list_code_files(repo_path: str) -> list[tuple[str, str, str]]:
    out = git_bytes(["ls-tree", "-r", "-l", "-z", "HEAD"], repo_path).decode("utf-8", errors="replace")
    files = []
    for entry in out.split("\0"):
        if not entry or "\t" not in entry:
            continue
        meta, path = entry.split("\t", 1)
        parts = meta.split()
        if len(parts) != 4:
            continue
        mode, kind, oid, size = parts
        if kind != "blob" or mode == "120000" or not size.isdigit():
            continue
        lang = LANG_BY_EXT.get(ext_of(path))
        if lang is None or int(size) > MAX_FILE_BYTES or is_noise(path):
            continue
        files.append((path, oid, lang))
        if len(files) >= MAX_CODE_FILES:
            break
    return files


def prefetch(repo_path: str, oids: list[str]) -> None:
    for start in range(0, len(oids), PREFETCH_BATCH):
        batch = oids[start:start + PREFETCH_BATCH]
        try:
            git_bytes(
                ["fetch", "origin", "--no-tags", "--no-write-fetch-head",
                 "--filter=blob:none", "--stdin"],
                repo_path, ("\n".join(batch) + "\n").encode(),
            )
        except CloneError:
            return


def read_blobs(repo_path: str, oids: list[str]) -> dict[str, bytes]:
    raw = git_bytes(["cat-file", "--batch"], repo_path, ("\n".join(oids) + "\n").encode(), timeout=600)
    blobs: dict[str, bytes] = {}
    pos = 0
    while pos < len(raw):
        end = raw.find(b"\n", pos)
        if end == -1:
            break
        header = raw[pos:end].split()
        pos = end + 1
        if len(header) == 3 and header[1] == b"blob":
            size = int(header[2])
            blobs[header[0].decode()] = raw[pos:pos + size]
            pos += size + 1
    return blobs


def collect_code_chunks(owner: str, name: str, repo_path: str, head_sha: str) -> list[dict]:
    base = canonical_url(owner, name)
    files = list_code_files(repo_path)
    if not files:
        return []
    oids = list({oid for _, oid, _ in files})
    prefetch(repo_path, oids)
    blobs = read_blobs(repo_path, oids)
    chunks: list[dict] = []
    for path, oid, lang in files:
        src = blobs.get(oid)
        if not src or b"\x00" in src:
            continue
        try:
            units = extract_units(lang, src)
        except Exception:
            continue
        for u in units:
            header = f"File: {path} (lines {u['start_line']}-{u['end_line']})\n"
            chunks.append(
                {
                    "kind": "code",
                    "ref_key": f"{path}:{u['symbol']}",
                    "title": f"{path} :: {u['symbol']}",
                    "content": (header + u["text"])[:STORE_LIMIT],
                    "url": f"{base}/blob/{head_sha}/{path}#L{u['start_line']}-L{u['end_line']}",
                    "metadata": {
                        "path": path,
                        "symbol": u["symbol"],
                        "unit_kind": u["kind"],
                        "language": lang,
                        "start_line": u["start_line"],
                        "end_line": u["end_line"],
                    },
                }
            )
            if len(chunks) >= MAX_CODE_CHUNKS:
                return chunks
    return chunks