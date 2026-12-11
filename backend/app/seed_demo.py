import argparse
import json
import sys
import time
import urllib.error
import urllib.request

DEMOS = ("octocat/Hello-World", "octocat/Spoon-Knife", "pallets/markupsafe")


def api(base: str, path: str, data: dict | None = None):
    req = urllib.request.Request(
        base + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as response:
        return json.load(response)


def main() -> int:
    parser = argparse.ArgumentParser(description="Index three public repositories for the AskRepo demo.")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--timeout", type=float, default=1800, help="Seconds to wait per repository.")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    try:
        repos = api(base, "/repos")
        ready = {f"{repo['owner']}/{repo['name']}".lower() for repo in repos if repo["ready"]}
        failed = False
        for demo in DEMOS:
            if demo.lower() in ready:
                print(f"{demo} is ready.", flush=True)
                continue
            job_id = api(base, "/repos", {"url": f"https://github.com/{demo}"})["job_id"]
            print(f"Indexing {demo} (job {job_id})", flush=True)
            deadline = time.monotonic() + args.timeout
            while time.monotonic() < deadline:
                job = api(base, f"/jobs/{job_id}")
                if job["status"] in ("done", "failed"):
                    print(f"{demo} {job['status']} — {job['error'] or job['progress']}", flush=True)
                    failed |= job["status"] == "failed"
                    break
                time.sleep(3)
            else:
                print(f"{demo} is still indexing. Check job {job_id} in the app.", file=sys.stderr)
                failed = True
        return int(failed)
    except urllib.error.HTTPError as exc:
        print(f"AskRepo returned HTTP {exc.code} — {exc.read().decode(errors='replace')}", file=sys.stderr)
    except OSError as exc:
        print(f"Could not reach AskRepo — {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
