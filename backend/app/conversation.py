import json
import re
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

HISTORY_TURNS = 4

FOLLOW_UP = re.compile(
    r"^\s*(?:(?:and|also|then)\b|(?:what|how) about\b|(?:why|how)\s*\??\s*$)|"
    r"\b(?:it|its|that|this|these|those|he|she|him|her|his|hers|they|them|their|earlier|above|previous|same|"
    r"former|latter|you mentioned|you said|i (?:said|mentioned|told|asked|named|called))\b",
    re.I,
)
CHAT_NOTE = re.compile(
    r"^\s*(?:please\s+)?(?:remember\b|(?:for|in) this (?:chat|conversation)\b|"
    r"(?:let's|let us) call\b|call (?:it|the|this)\b|(?:i|we) (?:call|use|prefer|am working on|are working on)\b|"
    r"my .{1,60}?\bis\b)",
    re.I,
)
CHAT_RECALL = re.compile(
    r"\b(?:do you remember|remind me what i|what did i|what have i|"
    r"(?:what|which|who|where) .{0,80}?\bi (?:say|said|mention|mentioned|tell|told|name|named|call|called|ask|asked))\b",
    re.I,
)


NAME_WORD = r"[^\W_]+(?:['\u2019.-][^\W_]+)*"
PERSON_QUESTION = re.compile(
    rf"^\s*(?:please\s+)?(?:tell me\s+)?who(?:\s+(?:is|was|are|were)|['\u2019]s)\s+"
    rf"({NAME_WORD}(?:\s+{NAME_WORD}){{0,4}})\s*[?.!]*\s*$",
    re.I,
)


class ContextPin(BaseModel):
    kind: Literal["file", "note", "answer"]
    title: str = Field(min_length=1, max_length=400)
    text: str = Field(default="", max_length=720)

    @field_validator("title", "text")
    @classmethod
    def normalize(cls, value: str) -> str:
        return value.replace("\x00", "").encode("utf-8", errors="replace").decode().strip()


class ChatTurn(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    answer: str = Field(default="", max_length=720)
    sources: list[Annotated[str, Field(max_length=480)]] = Field(default_factory=list, max_length=3)

    @field_validator("question", "answer")
    @classmethod
    def normalize(cls, value: str) -> str:
        return value.replace("\0", "").encode("utf-8", errors="replace").decode().strip()


def asks_about_known_person(question: str, history: list[ChatTurn]) -> bool:
    match = PERSON_QUESTION.match(question)
    if not match:
        return False
    name = match[1]
    if FOLLOW_UP.search(name):
        return False
    words = r"\s+".join(map(re.escape, name.split()))
    mention = re.compile(r"(?<!\w)" + words + r"(?!\w)", re.I)
    return any(
        mention.search(turn.answer) or (CHAT_NOTE.search(turn.question) and mention.search(turn.question))
        for turn in history
    )


def serialize_pins(pins: list[ContextPin]) -> str:
    return json.dumps([pin.model_dump() for pin in pins], ensure_ascii=True).replace("<", r"\u003c")


def serialize_history(history: list[ChatTurn]) -> str:
    # JSON keeps quoted text inside its own message, even when it contains prompt delimiters.
    messages = [
        {"user": turn.question, "assistant": turn.answer}
        for turn in history if turn.question
    ]
    return json.dumps(messages, ensure_ascii=True).replace("<", r"\u003c")
