# AskRepo capacity test

## What the results mean

A local Windows machine ran one Uvicorn process and PostgreSQL 16 with 100 synthetic login identities. The database held one repository with 250 commits and 1,000 code chunks. These short bursts measure the backend under controlled conditions. Production capacity still depends on the Render instance, real repository sizes, network latency, Gemini quotas and indexing activity.

## Before and after

Each user made one repository-list request, one workspace read and two streamed contributor questions, one cached and one uncached. Each stage ran four synchronized rounds. The SQL contributor route uses no model. Both runs completed 760 measured requests with zero errors. Each run excluded 100 cache warm-up requests. The baseline used fresh database connections. The optimized API used a six-connection pool, per-login quotas and two new indexes.

| Users | Before p95 ms | After p95 ms | Before requests/s | After requests/s | After API peak MiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 5 | 208.2 | 26.1 | 24.2 | 196.8 | 65.4 |
| 10 | 290.3 | 61.9 | 34.0 | 169.1 | 65.4 |
| 25 | 568.0 | 134.5 | 42.4 | 180.4 | 65.4 |
| 50 | 1080.9 | 244.8 | 42.1 | 183.9 | 65.4 |
| 100 | 2096.9 | 529.2 | 43.6 | 170.9 | 65.5 |

A repeat of the optimized mixed test at 100 users measured 507.3 ms p95 and 175.9 requests/s. Windows process startup costs for PostgreSQL connections may amplify the local benefit.

## Streamed text-search questions

Each stage sent one simultaneous uncached question per user through /ask/stream. PostgreSQL text retrieval, prompt assembly, response streaming, citation checks and caching ran normally. The generator was replaced with four chunks spaced 500 ms apart. All 190 responses contained a delta and a grounded, uncached final answer.

| Users | Completed response p50 ms | Completed response p95 ms | Requests/s | API peak MiB |
| ---: | ---: | ---: | ---: | ---: |
| 5 | 2049.2 | 2050.0 | 2.4 | 69.5 |
| 10 | 2045.5 | 2065.5 | 4.8 | 69.6 |
| 25 | 2136.2 | 2151.5 | 11.6 | 72.4 |
| 50 | 2635.6 | 2868.0 | 17.3 | 76.4 |
| 100 | 5113.6 | 5524.8 | 17.5 | 82.8 |

95% of completed requests finished within the p95 time. Memory is sampled process-tree RSS for the API only. Throughput nearly stopped growing above 50 simultaneous streams. For a provisional three-second completion target with this simulator, 50 passed and 100 did not. The small samples cannot establish a sustained user limit.

## Repeat locally

Run as a non-administrator. Install the backend requirements plus httpx and psutil. Set PG_BIN to the PostgreSQL bin directory containing initdb, pg_ctl and postgres. Run the following from the project root.

    python backend/bench.py

The script creates a temporary password-protected cluster, binds only to loopback and uses an isolated schema without pgvector. It replaces Gemini locally. Set DB_POOL_SIZE=0 for a comparison with pooling disabled on the current code. Each stage prints one JSON result. The test excludes the Next.js proxy, real OAuth, cold starts, concurrent indexing and external services.

## Deployment

DB_POOL_SIZE defaults to 6 per API process. Leave headroom for worker sessions, health checks and migrations. The queue permits up to 64 waiting pool clients and a five-second wait. The API returns 503 with Retry-After for unhandled pool exhaustion before streaming begins. Request limits use the authenticated provider subject, with IP fallback. Linked providers retain separate rate counters. Existing indexing concurrency stays at one worker.
