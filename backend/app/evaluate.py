import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import psycopg

from .config import settings

BASE = "http://localhost:8000"
HERE = Path(__file__).parent
PAUSE = 13
CITE_RE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def post(payload):
    req = urllib.request.Request(
        BASE + "/ask",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def ask(repo_id, question):
    for attempt in range(2):
        status, body = post({"repo_id": repo_id, "question": question})
        if status != 503:
            break
        time.sleep(30)
    return status, body


def cited_ids(answer):
    ids = set()
    for group in CITE_RE.findall(answer):
        ids.update(int(n) for n in re.split(r"\s*,\s*", group))
    return ids


def check(item, status, body):
    answer = body.get("answer", "") or ""
    sources = body.get("sources", []) or []
    haystack = (answer + " " + " ".join(s["title"] for s in sources)).lower()
    valid = {s["n"] for s in sources}
    keywords = item["keywords"]
    return {
        "status": status == 200,
        "route": body.get("route") == item["route"],
        "grounded": body.get("grounded") == item["grounded"],
        "off_topic": item.get("refusal_any", False) or bool(body.get("off_topic", False)) == item.get("off_topic", False),
        "keywords": (not keywords) or any(k.lower() in haystack for k in keywords),
        "citations": cited_ids(answer) <= valid and (item["grounded"] is False or bool(sources)),
    }


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "markupsafe"
    items = json.loads((HERE / "eval_questions.json").read_text(encoding="utf-8"))
    with psycopg.connect(settings.database_url) as conn:
        repo_id = conn.execute("SELECT id FROM repos WHERE name = %s", (name,)).fetchone()[0]
    results = []
    for i, item in enumerate(items, 1):
        started = time.time()
        status, body = ask(repo_id, item["q"])
        checks = check(item, status, body)
        passed = all(checks.values())
        failed = [k for k, v in checks.items() if not v]
        elapsed = round(time.time() - started, 1)
        print(f"{i:>2} {'PASS' if passed else 'FAIL'} {elapsed:>5}s {item['q'][:60]}" + ("" if passed else f"  -> {failed}"), flush=True)
        results.append({**item, "passed": passed, "failed": failed, "seconds": elapsed, "answer": body.get("answer"), "route_seen": body.get("route"), "grounded_seen": body.get("grounded"), "off_topic_seen": body.get("off_topic", False)})
        if body.get("route") == "rag" and i < len(items):
            time.sleep(PAUSE)
    total = sum(r["passed"] for r in results)
    rag_times = [r["seconds"] for r in results if r["route_seen"] == "rag"]
    print(f"\n{total}/{len(results)} passed | avg answer time: {round(sum(rag_times) / max(len(rag_times), 1), 1)}s")
    (HERE / "eval_results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


main()