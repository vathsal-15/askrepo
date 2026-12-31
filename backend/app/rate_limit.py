import hashlib
import time

from fastapi import HTTPException, Request

from .config import settings
from .db import connection

WINDOW = 60


def limit(request: Request, action: str, maximum: int) -> None:
    if not maximum:
        return
    now = int(time.time())
    bucket = now // WINDOW
    client = request.client.host if request.client else "unknown"
    # Only the authenticated proxy can set subject. Shared networks should not share one quota.
    subject = getattr(request.state, "subject", None)
    client = subject or getattr(request.state, "proxy_client", None) or client
    key = hashlib.sha256(f"{action}:{client}".encode()).hexdigest()
    with connection() as conn:
        count = conn.execute(
            """
            INSERT INTO request_limits (client_key, bucket, count) VALUES (%s, %s, 1)
            ON CONFLICT (client_key, bucket) DO UPDATE SET count = request_limits.count + 1
                WHERE request_limits.count < %s
            RETURNING count
            """,
            (key, bucket, maximum),
        ).fetchone()
        if bucket % 10 == 0:
            conn.execute("DELETE FROM request_limits WHERE bucket < %s", (bucket - 1,))
    if count is None:
        raise HTTPException(
            429, "Too many requests. Please try again shortly.",
            headers={"Retry-After": str(WINDOW - now % WINDOW)},
        )


def limit_questions(request: Request) -> None:
    limit(request, "questions", settings.question_rate_limit)


def limit_indexing(request: Request) -> None:
    limit(request, "indexing", settings.index_rate_limit)
