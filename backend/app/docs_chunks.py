from collections import Counter
from urllib.parse import quote

from .code_chunks import ext_of
from .code_parser import LANG_BY_EXT
from .ingest import is_noise
from .validation import canonical_url

STORE_LIMIT = 4000


def overview_chunk(owner: str, name: str, branch: str, entries: list[tuple[str, str, int]]) -> dict:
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
        "url": f"{canonical_url(owner, name)}/tree/{quote(branch)}",
        "metadata": {"default_branch": branch},
    }
