import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).parent
CITE_RE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def request(base: str, path: str, payload: dict | None = None):
    headers = {"Content-Type": "application/json"}
    if base in {"http://localhost:8000", "http://127.0.0.1:8000"}:
        headers["x-askrepo-proxy-token"] = os.getenv("ASKREPO_PROXY_TOKEN", "")
        headers["x-askrepo-user"] = "github:0"
    req = urllib.request.Request(
        base + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=110) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        return exc.code, json.load(exc)
    except (OSError, ValueError) as exc:
        return 0, {"detail": str(exc)}


def matches_source(value: str, url: str) -> bool:
    if re.fullmatch(r"/(?:issues|pull)/\d+", value):
        return urlsplit(url).path.endswith(value)
    return value.lower() in url.lower()


def check(item: dict, status: int, body: dict, repo: str) -> list[str]:
    if status != 200:
        return [f"HTTP {status} {body.get('detail', '')}"]
    answer = body.get("answer") or ""
    sources = body.get("sources") or []
    cited = {int(number) for match in CITE_RE.findall(answer) for number in match.split(",")}
    source_ids = {source["n"] for source in sources}
    source_urls = [urlsplit(source["url"] or "") for source in sources]
    repo_prefix = "/" + repo.lower() + "/"
    checks = {
        "route": body.get("route") == item["route"],
        "grounding": body.get("grounded") == item["grounded"],
        "refusal": "off_topic" not in item or bool(body.get("off_topic")) == item["off_topic"],
        "answer keywords": not item.get("keywords") or any(word.lower() in answer.lower() for word in item["keywords"]),
        "citations": (
            cited == source_ids
            and len(sources) == len(source_ids)
            and bool(source_ids) == item["grounded"]
            and all(url.scheme == "https" and url.netloc == "github.com"
                    and url.path.lower().startswith(repo_prefix) for url in source_urls)
        ),
        "expected source": not item.get("sources") or any(
            matches_source(value, source["url"] or "")
            for source in sources for value in item["sources"]
        ),
    }
    return [label for label, passed in checks.items() if not passed]


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate answers against the indexed MarkupSafe repository.")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--pause", type=float, default=2.1, help="Minimum interval between requests in seconds.")
    parser.add_argument("--output", type=Path, default=Path("eval_results.json"))
    parser.add_argument("--min-pass", type=float, default=0.0, help="Minimum required pass fraction from 0 to 1.")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    repo = "pallets/markupsafe"
    status, repos = request(base, "/repos")
    if status != 200:
        parser.error(f"Could not list repositories (HTTP {status}).")
    found = next((row for row in repos if f"{row['owner']}/{row['name']}".lower() == repo and row["ready"]), None)
    if found is None:
        parser.error("Index pallets/markupsafe before running the evaluation.")

    items = json.loads((HERE / "eval_questions.json").read_text(encoding="utf-8"))
    results = []
    for i, item in enumerate(items, 1):
        started = time.perf_counter()
        payload = {"repo_id": found["id"], "question": item["q"], **item.get("filters", {})}
        status, body = request(base, "/ask", payload)
        if status == 503:
            time.sleep(3)
            status, body = request(base, "/ask", payload)
        failed = check(item, status, body, repo)
        elapsed = time.perf_counter() - started
        outcome = "PASS" if not failed else "FAIL"
        print(f"{i:>2} {outcome} {elapsed:5.1f}s {item['q']}", end="", flush=True)
        print(f" ({', '.join(failed)})" if failed else "", flush=True)
        results.append({
            "question": item["q"], "status": status, "passed": not failed, "failed": failed,
            "seconds": round(elapsed, 3), "answer": body.get("answer"), "route": body.get("route"),
            "cached": body.get("cached", False), "sources": body.get("sources", []),
        })
        if i < len(items):
            time.sleep(max(0, args.pause - elapsed))

    passed = sum(result["passed"] for result in results)
    errors = sum(result["status"] != 200 for result in results)
    live = [result["seconds"] for result in results
            if result["status"] == 200 and result["route"] == "search" and not result["cached"]]
    report = {
        "repo": repo, "head_sha": found["head_sha"], "passed": passed, "total": len(results),
        "request_errors": errors, "uncached_search_mean_seconds": round(sum(live) / len(live), 3) if live else None,
        "results": results,
    }
    print(f"\n{passed}/{len(results)} passed, {errors} request errors. Results in {args.output}.")
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return int(errors > 0 or passed / len(results) < args.min_pass)


if __name__ == "__main__":
    sys.exit(main())
