import psycopg
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import cache
from .answer import answer_question
from .config import settings
from .llm import LLMError
from .who import is_who_question, who_answer

router = APIRouter()

VALID_KINDS = {"commit", "pr", "issue", "code", "doc", "overview"}


class AskRequest(BaseModel):
    repo_id: int
    question: str = Field(min_length=3, max_length=500)
    kinds: list[str] | None = None


@router.post("/ask")
def ask(body: AskRequest) -> dict:
    question = body.question.strip()
    if len(question) < 3:
        raise HTTPException(status_code=400, detail="Question is too short.")
    if body.kinds and not set(body.kinds) <= VALID_KINDS:
        raise HTTPException(status_code=400, detail="Unknown source kind.")
    with psycopg.connect(settings.database_url) as conn:
        found = conn.execute("SELECT 1 FROM repos WHERE id = %s", (body.repo_id,)).fetchone()
    if not found:
        raise HTTPException(status_code=404, detail="Repository not found.")
    if is_who_question(question):
        return {**who_answer(body.repo_id, question), "route": "who", "cached": False}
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