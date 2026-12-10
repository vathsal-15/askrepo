import json

import psycopg
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import cache
from .answer import answer_question, answer_stream
from .config import settings
from .llm import LLMError
from .who import is_who_question, who_answer

router = APIRouter()

VALID_KINDS = {"commit", "pr", "issue", "code", "doc", "overview"}


class AskRequest(BaseModel):
    repo_id: int
    question: str = Field(min_length=3, max_length=500)
    kinds: list[str] | None = None


def check_request(body: AskRequest) -> str:
    question = body.question.strip()
    if len(question) < 3:
        raise HTTPException(status_code=400, detail="Question is too short.")
    if body.kinds and not set(body.kinds) <= VALID_KINDS:
        raise HTTPException(status_code=400, detail="Unknown source kind.")
    with psycopg.connect(settings.database_url) as conn:
        found = conn.execute("SELECT 1 FROM repos WHERE id = %s", (body.repo_id,)).fetchone()
    if not found:
        raise HTTPException(status_code=404, detail="Repository not found.")
    return question


def sse(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"


@router.post("/ask")
def ask(body: AskRequest) -> dict:
    question = check_request(body)
    if is_who_question(question):
        return {"off_topic": False, **who_answer(body.repo_id, question), "route": "who", "cached": False}
    key = cache.make_key(body.repo_id, question, body.kinds)
    hit = cache.get(key)
    if hit:
        return {**hit, "route": "rag", "cached": True}
    try:
        result = answer_question(body.repo_id, question, body.kinds)
    except LLMError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    cache.put(key, body.repo_id, result)
    return {**result, "route": "rag", "cached": False}


@router.post("/ask/stream")
def ask_stream(body: AskRequest):
    question = check_request(body)

    def events():
        if is_who_question(question):
            yield sse({"type": "final", "result": {"off_topic": False, **who_answer(body.repo_id, question), "route": "who", "cached": False}})
            return
        key = cache.make_key(body.repo_id, question, body.kinds)
        hit = cache.get(key)
        if hit:
            yield sse({"type": "final", "result": {**hit, "route": "rag", "cached": True}})
            return
        try:
            for event in answer_stream(body.repo_id, question, body.kinds):
                if event["type"] == "final":
                    cache.put(key, body.repo_id, event["result"])
                    event = {"type": "final", "result": {**event["result"], "route": "rag", "cached": False}}
                yield sse(event)
        except LLMError as exc:
            yield sse({"type": "error", "message": str(exc)})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )