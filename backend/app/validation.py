import re
from urllib.parse import urlparse

OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


class InvalidRepoUrl(ValueError):
    pass


def parse_github_url(raw: str) -> tuple[str, str]:
    raw = (raw or "").strip()
    if not raw or len(raw) > 200:
        raise InvalidRepoUrl("URL is empty or too long")
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw
    if any(char.isspace() for char in raw):
        raise InvalidRepoUrl("URLs cannot contain whitespace")
    try:
        parsed = urlparse(raw)
        port = parsed.port
    except ValueError as exc:
        raise InvalidRepoUrl("Invalid GitHub URL") from exc
    if parsed.scheme not in ("http", "https"):
        raise InvalidRepoUrl("Only http(s) URLs are allowed")
    if parsed.username is not None or parsed.password is not None or port is not None:
        raise InvalidRepoUrl("Credentials and ports are not allowed")
    if (parsed.hostname or "").lower() not in ("github.com", "www.github.com"):
        raise InvalidRepoUrl("Only github.com repositories are supported")
    if parsed.query or parsed.fragment:
        raise InvalidRepoUrl("Query strings and fragments are not allowed")
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        raise InvalidRepoUrl("URL must look like github.com/owner/repo")
    owner, name = parts[0], parts[1]
    if name.endswith(".git"):
        name = name[:-4]
    if len(parts) > 2 and parts[2] not in ("tree", "blob", "commits", "pulls", "issues"):
        raise InvalidRepoUrl("URL must point to the repository root")
    if not OWNER_RE.match(owner) or not REPO_RE.match(name) or name in (".", ".."):
        raise InvalidRepoUrl("Invalid owner or repository name")
    return owner, name


def canonical_url(owner: str, name: str) -> str:
    return f"https://github.com/{owner}/{name}"