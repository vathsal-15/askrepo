import json
import logging
import time
import urllib.error
import urllib.request

from .config import settings

BASE = "https://generativelanguage.googleapis.com/v1beta"
FALLBACK_MODELS = ["gemini-3.5-flash-lite", "gemini-3.6-flash"]
PRIMARY_TIMEOUT = 15
FALLBACK_TIMEOUT = 25
log = logging.getLogger("uvicorn.error")


class LLMError(Exception):
    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def request(method: str, path: str, body: dict | None = None, timeout: float = 40) -> dict:
    if not settings.gemini_api_key:
        raise LLMError("GEMINI_API_KEY is not set")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path,
        data=data,
        method=method,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": settings.gemini_api_key,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        name = path.split(":")[0].rsplit("/", 1)[-1]
        if exc.code == 429:
            raise LLMError(f"Free AI quota reached for {name}. Try again later.", retryable=True)
        if exc.code in (500, 502, 503, 504):
            raise LLMError(f"{name} is busy right now (error {exc.code}). Try again in a moment.", retryable=True)
        if exc.code == 404:
            raise LLMError(f"Model '{name}' not found.", retryable=True)
        if exc.code in (400, 401, 403):
            raise LLMError("Gemini rejected the request. Check GEMINI_API_KEY and GEMINI_MODEL.")
        raise LLMError(f"Gemini error {exc.code}")
    except (urllib.error.URLError, TimeoutError):
        raise LLMError("Could not reach Gemini", retryable=True)


def list_models() -> list[str]:
    data = request("GET", "/models?pageSize=100")
    return [
        m["name"].removeprefix("models/")
        for m in data.get("models", [])
        if "generateContent" in m.get("supportedGenerationMethods", [])
    ]


def generate(prompt: str, system: str | None = None, temperature: float = 0.2) -> str:
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature},
    }
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    models = list(dict.fromkeys([settings.gemini_model, *FALLBACK_MODELS]))
    last: LLMError | None = None
    for index, model in enumerate(models):
        timeout = PRIMARY_TIMEOUT if index == 0 else FALLBACK_TIMEOUT
        started = time.time()
        try:
            data = request("POST", f"/models/{model}:generateContent", body, timeout=timeout)
            parts = data["candidates"][0]["content"]["parts"]
            log.info("llm model=%s seconds=%.1f ok", model, time.time() - started)
            return "".join(p.get("text", "") for p in parts).strip()
        except LLMError as exc:
            log.info("llm model=%s seconds=%.1f error=%s", model, time.time() - started, exc)
            last = exc
            if not exc.retryable:
                raise
        except (KeyError, IndexError):
            log.info("llm model=%s seconds=%.1f error=no answer", model, time.time() - started)
            last = LLMError("Gemini returned no answer", retryable=True)
    raise last