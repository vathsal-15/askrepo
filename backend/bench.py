"""Local benchmark. Creates and removes its own Postgres cluster; never reads a production URL."""
import asyncio
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

import httpx
import psycopg
import psutil

ROOT = Path(__file__).resolve().parent
LEVELS = (5, 10, 25, 50, 100)
ACTIONS = ("/account/repos", "/workspace", "ask", "uncached")


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def seed(url):
    # Render's text-only mode. These requests never call vector operators.
    schema = (ROOT / "app/schema.sql").read_text(encoding="utf-8")
    fingerprint = hashlib.sha256(schema.encode()).hexdigest()
    schema = schema.replace("CREATE EXTENSION IF NOT EXISTS vector;", "").replace("vector(384)", "real[]")
    schema = "\n".join(line for line in schema.splitlines() if "USING hnsw" not in line)
    with psycopg.connect(url) as conn:
        conn.execute(schema)
        conn.execute("CREATE TABLE schema_versions (fingerprint text PRIMARY KEY)")
        conn.execute("INSERT INTO schema_versions VALUES (%s)", (fingerprint,))
        conn.execute("""
          INSERT INTO repos(owner,name,url) VALUES ('fixture','sample','https://github.com/fixture/sample');
          INSERT INTO jobs(repo_id,status) VALUES (1,'done');
          INSERT INTO workspace_jobs SELECT 'google:' || n, 1 FROM generate_series(1,100) n;
          INSERT INTO commits(repo_id,sha,author_name,message)
            SELECT 1,n::text,'dev'||(n%8),'Update parser' FROM generate_series(1,250) n;
          INSERT INTO chunks(repo_id,kind,ref_key,title,content)
            SELECT 1,'code',n::text,'module '||n,'function parse input '||n FROM generate_series(1,1000) n;
          ANALYZE;
        """)


async def exercise(api, token, pid):
    proc = psutil.Process(pid)
    peak = 0
    processes = [proc, *proc.children(recursive=True)]

    async def monitor():
        nonlocal peak
        while True:
            peak = max(peak, sum(p.memory_info().rss for p in processes))
            await asyncio.sleep(.05)

    async with httpx.AsyncClient(base_url=api, timeout=30, trust_env=False,
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=100)) as client:
        async def request(user, action, level=0):
            headers = {"x-askrepo-proxy-token": token, "x-askrepo-user": f"google:{user}",
                       "x-askrepo-client-ip": f"192.0.2.{user}"}
            start = time.perf_counter()
            try:
                if action == "stream":
                    res = await client.post("/ask/stream", headers=headers,
                        json={"repo_id": 1, "question": "parse input" + ("!" * level)})
                    valid = all(marker in res.text for marker in (
                        '"type": "delta"', '"type": "final"', '"grounded": true', '"cached": false'))
                elif action in ("ask", "uncached"):
                    question = "Who contributes the most?" + ("!" * level if action == "uncached" else "")
                    res = await client.post("/ask/stream", headers=headers,
                        json={"repo_id": 1, "question": question})
                    valid = '"type": "final"' in res.text and '"route": "sql"' in res.text
                    if level:
                        valid = valid and ('"cached": true' if action == "ask" else '"cached": false') in res.text
                else:
                    res = await client.get(action, headers=headers)
                    valid = res.is_success and (res.json()[0]["id"] == 1 if action == "/account/repos" else "revision" in res.json())
                error = None if valid and res.is_success else str(res.status_code)
            except Exception as exc:
                error = type(exc).__name__
            return (time.perf_counter() - start) * 1000, error

        monitor_task = asyncio.create_task(monitor())
        try:
            # Prime the SQL contributor answer cache once for each distinct user.
            for i in range(1, 101, 10):
                warm = await asyncio.gather(*(request(n, "ask") for n in range(i,i+10)))
                if any(e for _,e in warm):
                    raise RuntimeError(f"Warm-up failed: {warm}")
            stages = [(kind, n) for kind in ("mixed", "stream") for n in LEVELS]
            for level, (kind, size) in enumerate(stages, 1):
                actions = ACTIONS if kind == "mixed" else ("stream",)
                peak = 0
                samples = []
                start = time.perf_counter()
                for turn in range(len(actions)):
                    samples.extend(await asyncio.gather(*(request(n, actions[(n+turn)%len(actions)], level)
                                                           for n in range(1, size+1))))
                elapsed = time.perf_counter() - start
                peak = max(peak, sum(p.memory_info().rss for p in processes))
                times = sorted(ms for ms,err in samples if not err)
                errors = [err for _,err in samples if err]
                def percentile(q):
                    return round(times[math.ceil(len(times)*q)-1],1) if times else None
                print(json.dumps(dict(kind=kind, users=size, requests=len(samples), p50_ms=percentile(.5),
                    p95_ms=percentile(.95), successful_rps=round(len(times)/elapsed,1),
                    errors={key:errors.count(key) for key in set(errors)},
                    api_peak_mib=round(peak/1048576,1))),flush=True)
        finally:
            monitor_task.cancel()


def fake_stream(prompt, **kwargs):
    # Two seconds of blocking provider time with four partial responses.
    for part in ("The parser reads ", "input in ", "the sample ", "module [1]."):
        time.sleep(.5)
        yield part


def serve():
    if not os.environ.get("DATABASE_URL", "").startswith("postgresql://bench:") or "@127.0.0.1:" not in os.environ["DATABASE_URL"]:
        raise RuntimeError("Only the temporary loopback cluster is supported")
    import uvicorn
    from app import answer
    from app.main import app
    answer.generate_stream = fake_stream
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[2]), log_level="error")


def main():
    pg = Path(os.environ["PG_BIN"]).resolve()
    with tempfile.TemporaryDirectory(prefix="askrepo-bench-") as folder:
        root = Path(folder)
        data = root / "data"
        password = secrets.token_hex(20)
        password_file = root / "pass"
        password_file.write_text(password)
        db_port = port()
        subprocess.run([pg/"initdb", "-D", data, "-U", "bench", "--auth=scram-sha-256",
                        "--pwfile", password_file, "--locale=C", "-E", "UTF8"],check=True,stdout=subprocess.DEVNULL)
        ctl = [pg/"pg_ctl","-D",data,"-w"]
        subprocess.run([*ctl,"-l",root/"postgres.log","-o",f"-p {db_port} -h 127.0.0.1","start"],check=True)
        try:
            url = f"postgresql://bench:{password}@127.0.0.1:{db_port}/postgres"
            seed(url)
            api_port = port()
            token = secrets.token_hex(20)
            env = dict(os.environ, PYTHONPATH=str(ROOT), DATABASE_URL=url, ASKREPO_PROXY_TOKEN=token,
                       RENDER_EXTERNAL_HOSTNAME="", ASKREPO_TEXT_SEARCH_ONLY="1", GEMINI_API_KEY="", GITHUB_TOKEN="")
            server = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "serve", str(api_port)], env=env, cwd=root
            )
            try:
                for _ in range(200):
                    if server.poll() is not None:
                        raise RuntimeError("Local API stopped")
                    try:
                        socket.create_connection(("127.0.0.1",api_port), .2).close()
                        break
                    except OSError:
                        time.sleep(.1)
                asyncio.run(exercise(f"http://127.0.0.1:{api_port}",token,server.pid))
            finally:
                for child in psutil.Process(server.pid).children(recursive=True) if server.poll() is None else []:
                    child.terminate()
                server.terminate()
                server.wait()
        finally:
            subprocess.run([*ctl,"stop","-m","fast"],check=True)


if __name__ == "__main__":
    serve() if sys.argv[1:2] == ["serve"] else main()
