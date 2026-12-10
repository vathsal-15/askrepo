import re
from collections import Counter

from .code_chunks import ext_of, git_bytes, prefetch, read_blobs
from .code_parser import LANG_BY_EXT
from .ingest import is_noise
from .validation import canonical_url

DOC_EXTS = {".md", ".markdown", ".rst", ".txt"}
DOC_DIRS = ("docs/", "doc/")
SKIP_NAMES = ("license", "licence", "copying", "notice", "authors", "code_of_conduct")
MAX_DOC_FILE_BYTES = 150_000
MAX_DOC_FILES = 60
MAX_DOC_CHUNKS = 400
CHUNK_CHARS = 1400
STORE_LIMIT = 4000
UNDERLINE_RE = re.compile(r"[=\-~^#*+]{3,}")


def list_tree(repo_path: str) -> list[tuple[str, str, int]]:
    out = git_bytes(["ls-tree", "-r", "-l", "-z", "HEAD"], repo_path).decode("utf-8", errors="replace")
    entries = []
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
        entries.append((path, oid, int(size)))
    return entries


def is_doc(path: str, size: int) -> bool:
    if ext_of(path) not in DOC_EXTS or size > MAX_DOC_FILE_BYTES or is_noise(path):
        return False
    base = path.rsplit("/", 1)[-1].lower()
    if base.startswith(SKIP_NAMES):
        return False
    return "/" not in path or path.lower().startswith(DOC_DIRS)


def doc_priority(path: str) -> tuple[int, str]:
    base = path.rsplit("/", 1)[-1].lower()
    if "/" not in path and base.startswith("readme"):
        return (0, path)
    return (1 if "/" not in path else 2, path)


def heading_of(block: str) -> str | None:
    lines = block.strip().splitlines()
    if lines and lines[0].startswith("#"):
        return lines[0].lstrip("#").strip() or None
    if len(lines) >= 2 and lines[0].strip() and UNDERLINE_RE.fullmatch(lines[1].strip()):
        return lines[0].strip()
    return None


def split_doc(text: str) -> list[tuple[str, str]]:
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text.replace("\r\n", "\n")) if b.strip()]
    pieces: list[tuple[str, str]] = []
    current = ""
    current_heading = ""
    heading = ""
    for block in blocks:
        found = heading_of(block)
        if found:
            if current:
                pieces.append((current_heading, current))
                current = ""
            heading = found
        elif current and len(current) + len(block) + 2 > CHUNK_CHARS:
            pieces.append((current_heading, current))
            current = ""
        if not current:
            current_heading = heading
        current = f"{current}\n\n{block}" if current else block
    if current:
        pieces.append((current_heading, current))
    return pieces


def overview_chunk(owner: str, name: str, branch: str, base: str, entries: list[tuple[str, str, int]]) -> dict:
    folders: Counter = Counter()
    root_files: list[str] = []
    languages: Counter = Counter()
    for path, _, _ in entries:
        if is_noise(path):
            continue
        head, sep, _ = path.partition("/")
        if sep:
            folders[head] += 1
        else:
            root_files.append(head)
        lang = LANG_BY_EXT.get(ext_of(path))
        if lang:
            languages[lang] += 1
    lines = [f"Repository overview for {owner}/{name}", f"Default branch: {branch}"]
    if folders:
        lines.append("Top-level folders:")
        lines += [f"- {d}/ ({n} files)" for d, n in folders.most_common(25)]
    if root_files:
        lines.append("Top-level files:")
        lines += [f"- {f}" for f in sorted(root_files)[:40]]
    if languages:
        lines.append("Languages by file count:")
        lines += [f"- {lang}: {n}" for lang, n in languages.most_common(6)]
    return {
        "kind": "overview",
        "ref_key": "overview",
        "title": f"Repository overview: {owner}/{name}",
        "content": "\n".join(lines)[:STORE_LIMIT],
        "url": f"{base}/tree/{branch}",
        "metadata": {"default_branch": branch},
    }


def collect_doc_chunks(owner: str, name: str, repo_path: str, head_sha: str, branch: str) -> list[dict]:
    base = canonical_url(owner, name)
    entries = list_tree(repo_path)
    chunks = [overview_chunk(owner, name, branch, base, entries)]
    docs = sorted((e for e in entries if is_doc(e[0], e[2])), key=lambda e: doc_priority(e[0]))[:MAX_DOC_FILES]
    if not docs:
        return chunks
    oids = list({oid for _, oid, _ in docs})
    prefetch(repo_path, oids)
    blobs = read_blobs(repo_path, oids)
    for path, oid, _ in docs:
        raw = blobs.get(oid)
        if not raw or b"\x00" in raw:
            continue
        for i, (heading, body) in enumerate(split_doc(raw.decode("utf-8", errors="replace"))):
            title = f"{path} :: {heading}" if heading else path
            chunks.append(
                {
                    "kind": "doc",
                    "ref_key": f"{path}#{i}",
                    "title": title[:200],
                    "content": f"File: {path}\n{body}"[:STORE_LIMIT],
                    "url": f"{base}/blob/{head_sha}/{path}",
                    "metadata": {"path": path, "heading": heading},
                }
            )
            if len(chunks) > MAX_DOC_CHUNKS:
                return chunks
    return chunks