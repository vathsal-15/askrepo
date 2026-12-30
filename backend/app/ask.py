import json
import logging
from contextlib import closing

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import Field

from . import cache
from .workspaces import require_repo
from .answer import answer_stream
from .config import settings
from .conversation import CHAT_NOTE, CHAT_RECALL, FOLLOW_UP, HISTORY_TURNS, ChatTurn, ContextPin
from .filters import SOURCE_KINDS, SearchFilters
from .llm import LLMError
from .rate_limit import limit_questions
from .repo_versions import VersionPair, comparison
from .telemetry import RequestMetrics
from .who import is_contributor_question, who_answer

router = APIRouter(dependencies=[Depends(limit_questions)])
log = logging.getLogger("uvicorn.error")


class AskRequest(SearchFilters):
    repo_id: int
    question: str = Field(min_length=3, max_length=500)
    kinds: list[str] | None = Field(default=None, max_length=len(SOURCE_KINDS))
    history: list[ChatTurn] = Field(default_factory=list, max_length=HISTORY_TURNS)
    pins: list[ContextPin] = Field(default_factory=list, max_length=5)
    comparison: VersionPair | None = None


def check_request(body: AskRequest) -> tuple[str, int]:
    question = body.question.strip()
    if len(question) < 3 or "\0" in question:
        raise HTTPException(400, "Enter a valid question with at least three characters.")
    if body.kinds and not set(body.kinds) <= set(SOURCE_KINDS):
        raise HTTPException(400, "Unknown source kind.")
    with psycopg.connect(settings.database_url) as conn:
        found = conn.execute("SELECT index_revision FROM repos WHERE id = %s", (body.repo_id,)).fetchone()
    if found is None:
        raise HTTPException(404, "Repository not found.")
    return question, found[0]


def events(body: AskRequest, question: str, revision: int, endpoint: str, subject: str = ""):
    metrics = RequestMetrics(endpoint, body.repo_id)
    outcome = "interrupted"
    filters = SearchFilters.model_validate(body.model_dump())
    try:
        # Context-dependent answers should not be served to other chats or stored in the shared cache.
        key = None
        if subject and not (body.history or body.pins or body.comparison or CHAT_NOTE.search(question)):
            key = cache.make_key(body.repo_id, revision, subject + "\n" + question, body.kinds, filters)
        hit = cache.get(key) if key else None
        if hit is not None:
            outcome = "cached"
            yield {"type": "final", "result": {**hit, "cached": True}}
            return
        follow_up = bool((body.history or body.pins) and FOLLOW_UP.search(question))
        use_sql = (
            not body.comparison
            and (not body.kinds or "commit" in body.kinds)
            and is_contributor_question(question)
            and not CHAT_RECALL.search(question)
            and (not follow_up or bool(filters.path))
        )
        if use_sql:
            result = {"off_topic": False, **who_answer(body.repo_id, question, filters), "route": "sql"}
            if key:
                cache.put(key, body.repo_id, result)
            outcome = "sql"
            yield {"type": "final", "result": {**result, "cached": False}}
            return
        diff = comparison(body.repo_id, body.comparison) if body.comparison else None
        for item in answer_stream(body.repo_id, question, body.kinds, filters, metrics, body.history, body.pins, diff):
            if item["type"] == "final":
                result = {**item["result"], "route": "search"}
                if diff is not None:
                    result["comparison"] = {"base": diff["base"], "head": diff["head"]}
                if key and not result.get("conversation_context"):
                    cache.put(key, body.repo_id, result)
                outcome = "search"
                item = {"type": "final", "result": {**result, "cached": False}}
            yield item
    except HTTPException as exc:
        outcome = "upstream_error"
        yield {"type": "error", "message": str(exc.detail)}
    except LLMError as exc:
        outcome = "provider_error"
        yield {"type": "error", "message": str(exc)}
    except Exception:
        outcome = "error"
        log.exception("Answer failed for repository %s", body.repo_id)
        yield {"type": "error", "message": "The answer could not be generated. Please try again."}
    finally:
        metrics.report(outcome)


@router.post("/ask")
def ask(body: AskRequest, request: Request) -> dict:
    require_repo(request, body.repo_id)
    question, revision = check_request(body)
    with closing(events(body, question, revision, "json", request.state.subject)) as items:
        for item in items:
            if item["type"] == "error":
                raise HTTPException(503, item["message"])
            if item["type"] == "final":
                return item["result"]
    raise HTTPException(503, "The server did not finish the answer.")


@router.post("/ask/stream")
def ask_stream(body: AskRequest, request: Request):
    require_repo(request, body.repo_id)
    question, revision = check_request(body)
    return StreamingResponse(
        (f"data: {json.dumps(item)}\n\n" for item in events(body, question, revision, "stream", request.state.subject)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
