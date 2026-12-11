import codecs
import os
import subprocess
from collections.abc import Callable, Iterator
from urllib.parse import quote

from .clone import MAX_FILE_BYTES, CloneError
from .code_parser import LANG_BY_EXT, extract_units
from .validation import canonical_url

BATCH_BYTES = 4 * 1024 * 1024
BATCH_FILES = 64
CHUNK_CHARS = 1200
DOC_EXTS = {".md", ".markdown", ".mdx", ".rst", ".txt", ".adoc"}
DOC_NAMES = {"readme", "license", "licence", "copying", "notice", "changelog", "authors"}
BOM_ENCODINGS = (
    (codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16"),
)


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
            cmd, cwd=cwd, input=data, capture_output=True, timeout=timeout, env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise CloneError("git command timed out") from exc
    if result.returncode != 0:
        raise CloneError(result.stderr.decode("utf-8", errors="replace").strip()[:300])
    return result.stdout


def ext_of(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    dot = name.rfind(".")
    return name[dot:].lower() if dot != -1 else ""


def list_tree(repo_path: str) -> list[tuple[str, str, int]]:
    data = git_bytes(["ls-tree", "-r", "-z", "HEAD"], repo_path)
    entries = []
    for entry in data.split(b"\0"):
        if not entry:
            continue
        info, path = entry.split(b"\t", 1)
        mode, kind, oid = info.split()
        if kind == b"blob" and mode in (b"100644", b"100755"):
            entries.append((path.decode("utf-8", errors="replace"), oid.decode()))

    sizes = {}
    oids = list(dict.fromkeys(oid for _, oid in entries))
    for start in range(0, len(oids), 128):
        batch = oids[start:start + 128]
        batch_input = ("\n".join(batch) + "\n").encode()
        output = git_bytes(["cat-file", "--batch-check"], repo_path, batch_input)
        for line in output.splitlines():
            oid, kind, *size = line.split()
            if kind != b"blob" or not size:
                raise CloneError("Git could not inspect every file in the current revision")
            sizes[oid.decode()] = int(size[0])
    return [(path, oid, sizes[oid]) for path, oid in entries]


def read_blobs(repo_path: str, oids: list[str]) -> dict[str, bytes]:
    if not oids:
        return {}
    batch_input = ("\n".join(oids) + "\n").encode()
    raw = git_bytes(["cat-file", "--batch"], repo_path, batch_input, timeout=600)
    blobs = {}
    position = 0
    while position < len(raw):
        end = raw.find(b"\n", position)
        if end == -1:
            break
        header = raw[position:end].split()
        position = end + 1
        if len(header) == 3 and header[1] == b"blob":
            size = int(header[2])
            blobs[header[0].decode()] = raw[position:position + size]
            position += size + 1
    if blobs.keys() != set(oids):
        raise CloneError("Git could not read every file in the current revision")
    return blobs


def file_batches(entries: list[tuple[str, str, int]]):
    batch = []
    size = 0
    for entry in entries:
        file_size = entry[2] if entry[2] <= MAX_FILE_BYTES else 0
        if batch and (size + file_size > BATCH_BYTES or len(batch) == BATCH_FILES):
            yield batch
            batch, size = [], 0
        batch.append(entry)
        size += file_size
    if batch:
        yield batch


def decode_text(data: bytes) -> str | None:
    encoding = next((encoding for bom, encoding in BOM_ENCODINGS if data.startswith(bom)), None)
    if encoding is None and b"\0" in data:
        return None
    try:
        text = data.decode(encoding or "utf-8-sig")
    except UnicodeError:
        if encoding or data.startswith((b"%PDF-", b"PK\x03\x04", b"\x1f\x8b")):
            return None
        text = data.decode("cp1252", errors="replace")
    sample = text[:8192]
    invalid = sum(char == "\ufffd" or not (char.isprintable() or char in "\n\r\t\f") for char in sample)
    if "\0" in text or (sample and invalid * 20 > len(sample)):
        return None
    return text.replace("\r\n", "\n").replace("\r", "\n")


def text_windows(text: str, first_line: int = 1) -> Iterator[tuple[int, int, str]]:
    start = 0
    line = first_line
    while start < len(text):
        end = min(start + CHUNK_CHARS, len(text))
        if end < len(text):
            newline = text.rfind("\n", start + CHUNK_CHARS // 2, end)
            if newline >= 0:
                end = newline + 1
        body = text[start:end]
        newlines = body.count("\n")
        if body.strip():
            yield line, line + newlines - int(body.endswith("\n")), body
        line += newlines
        start = end


def file_chunk(
    path: str, url: str, kind: str, start: int, end: int, text: str, ref: str,
    symbol: str | None = None, language: str | None = None,
) -> dict:
    lines = f"{start}-{end}" if start != end else str(start)
    return {
        "kind": kind,
        "ref_key": f"{path}:{ref}",
        "title": f"{path} :: {symbol}" if symbol else f"{path} (lines {lines})",
        "content": f"File: {path}\n{text}",
        "url": f"{url}#L{start}-L{end}" if start != end else f"{url}#L{start}",
        "metadata": {
            "path": path, "symbol": symbol, "language": language,
            "start_line": start, "end_line": end,
        },
    }


def chunks_for_file(path: str, url: str, text: str) -> Iterator[dict]:
    extension = ext_of(path)
    name = path.rsplit("/", 1)[-1].lower()
    kind = "doc" if extension in DOC_EXTS or name in DOC_NAMES else "code"
    language = LANG_BY_EXT.get(extension)

    for i, (start, end, contents) in enumerate(text_windows(text)):
        yield file_chunk(path, url, kind, start, end, contents, f"lines:{i}", language=language)
    if language:
        try:
            units = extract_units(language, text.encode("utf-8"))
        except (RecursionError, ValueError):
            return
        for unit in units:
            # The line chunks cover the complete file. A symbol excerpt makes named definitions easy to find.
            for start, end, contents in text_windows(unit["text"], unit["start_line"]):
                yield file_chunk(
                    path, url, kind, start, end, contents, f"symbol:{unit['symbol']}:{start}",
                    symbol=unit["symbol"], language=language,
                )
                break


def collect_file_chunks(
    owner: str, name: str, repo_path: str, head_sha: str, entries: list[tuple[str, str, int]],
    report: Callable[[int, int], None],
) -> tuple[list[dict], list[tuple[str, str]]]:
    base = canonical_url(owner, name)
    chunks = []
    files = []
    for batch in file_batches(entries):
        oids = list(dict.fromkeys(oid for _, oid, size in batch if 0 < size <= MAX_FILE_BYTES))
        blobs = read_blobs(repo_path, oids)
        for path, oid, size in batch:
            if size == 0:
                files.append((path, "empty"))
                continue
            if size > MAX_FILE_BYTES:
                files.append((path, "oversize"))
                continue
            text = decode_text(blobs[oid])
            if text is None:
                files.append((path, "binary"))
            elif not text.strip():
                files.append((path, "empty"))
            else:
                files.append((path, "indexed"))
                url = f"{base}/blob/{head_sha}/{quote(path)}"
                chunks.extend(chunks_for_file(path, url, text))
        report(len(files), len(entries))
    return chunks, files
