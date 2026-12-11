import json
import time
import urllib.error
import urllib.request

import psycopg

from .config import settings

QUESTIONS = [
    {"q": "Why was the return type of escape fixed to return Markup?", "route": "search", "grounded": True, "expect": [("commit", "a009444")]},
    {"q": "How was the XSS hole in Markup.format() plugged?", "route": "search", "grounded": True, "expect": [("pr", "21")]},
    {"q": "What was the goal of the PyPy compatibility work?", "route": "search", "grounded": True, "expect": [("pr", "2")]},
    {"q": "Why was unescape made idempotent?", "route": "search", "grounded": True, "expect": [("pr", "7"), ("pr", "20")]},
    {"q": "What went wrong when Markup.format was called with objects returning non-ASCII text?", "route": "search", "grounded": True, "expect": [("issue", "49")]},
    {"q": "Why did people ask for Python wheel support?", "route": "search", "grounded": True, "expect": [("issue", "33"), ("issue", "45")]},
    {"q": "What problem did the fix for tuple-based string interpolation address?", "route": "search", "grounded": True, "expect": [("pr", "9")]},
    {"q": "Which change restored Python 3.2 compatibility?", "route": "search", "grounded": True, "expect": [("pr", "13")]},
    {"q": "What caused the TypeError saying object.__new__(Markup) is not safe?", "route": "search", "grounded": True, "expect": [("issue", "50")]},
    {"q": "Why were tests added for subclassing Markup and overriding escape?", "route": "search", "grounded": True, "expect": [("pr", "6")]},
    {"q": "Who knows the escape function?", "route": "sql", "grounded": True, "top": "David Lord"},
    {"q": "Who contributes the most?", "route": "sql", "grounded": True, "top": "David Lord"},
    {"q": "How does the payment checkout system work?", "route": "search", "grounded": False},
    {"q": "Who works on the payment checkout system?", "route": "sql", "grounded": False},
]


def _post(repo_id, question):
    body = json.dumps({"repo_id": repo_id, "question": question}).encode()
    for attempt in range(2):
        req = urllib.request.Request(
            "http://localhost:8000/ask", data=body, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return resp.status, json.load(resp)
        except urllib.error.HTTPError as exc:
            payload = json.load(exc)
            if exc.code == 503 and attempt == 0:
                time.sleep(65)
                continue
            return exc.code, payload
    return 503, {}


def _hit(sources, kind, key):
    for s in sources:
        if s["kind"] != kind:
            continue
        if kind == "commit" and key in s["url"]:
            return True
        if kind != "commit" and s["url"].rstrip("/").endswith("/" + key):
            return True
    return False


def _check(case, status, r):
    if status != 200:
        return False, f"HTTP {status}: {r.get('detail')}"
    if r.get("route") != case["route"]:
        return False, f"route was {r.get('route')}"
    if r.get("grounded") != case["grounded"]:
        return False, f"grounded was {r.get('grounded')}"
    if "top" in case and f"1. {case['top']}" not in r.get("answer", ""):
        return False, "wrong top author"
    if not case["grounded"] and r.get("sources"):
        return False, "sources returned on a not-found answer"
    expect = case.get("expect")
    if expect and not any(_hit(r["sources"], k, v) for k, v in expect):
        return False, "expected source not cited; got " + ", ".join(s["url"] for s in r["sources"])
    return True, ""


def run(repo_name="markupsafe"):
    with psycopg.connect(settings.database_url) as conn:
        repo_id = conn.execute("SELECT id FROM repos WHERE name = %s", (repo_name,)).fetchone()[0]
    results = []
    for i, case in enumerate(QUESTIONS, 1):
        start = time.time()
        status, r = _post(repo_id, case["q"])
        ok, reason = _check(case, status, r)
        secs = time.time() - start
        print(f"{i:>2} {'PASS' if ok else 'FAIL'} {case['route']:<6} {secs:5.1f}s {case['q'][:62]}")
        if not ok:
            print(f"      -> {reason}")
        results.append(ok)
        if r.get("route") == "search" or status == 503:
            time.sleep(13)
    print(f"\n{sum(results)}/{len(results)} passed")
    return results