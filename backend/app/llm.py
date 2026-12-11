import json
import logging
from http.client import HTTPException
import urllib.error
import urllib.request
from collections.abc import Iterator
from urllib.parse import quote

from .config import settings
from .telemetry import RequestMetrics

BASE = "https://generativelanguage.googleapis.com/v1beta"
PRIMARY_TIMEOUT = 20
FALLBACK_TIMEOUT = 25
log = logging.getLogger("uvicorn.error")


class LLMError(Exception):
    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def map_http_error(code: int, model: str) -> LLMError:
    if code == 429:
        return LLMError(f"AI quota reached for {model}. Try again later.", retryable=True)
    if code == 404 or code >= 500:
        return LLMError(f"{model} is unavailable. Try again shortly.", retryable=True)
    if code in (400, 401, 403):
        return LLMError("Gemini rejected the request. Check GEMINI_API_KEY and GEMINI_MODEL.")
    return LLMError(f"Gemini error {code}")


def open_url(method: str, path: str, body: dict | None, timeout: float, model: str = "Gemini"):
    if not settings.gemini_api_key:
        raise LLMError("GEMINI_API_KEY is not set")
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"Content-Type": "application/json", "x-goog-api-key": settings.gemini_api_key},
    )
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise map_http_error(exc.code, model) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise LLMError("Could not reach Gemini", retryable=True) from exc


def list_models() -> list[str]:
    with open_url("GET", "/models?pageSize=100", None, PRIMARY_TIMEOUT) as resp:
        data = json.load(resp)
    return [
        model["name"].removeprefix("models/")
        for model in data.get("models", [])
        if "generateContent" in model.get("supportedGenerationMethods", [])
    ]


def build_body(prompt: str, system: str | None, temperature: float) -> dict:
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature},
    }
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    return body


def model_chain() -> list[str]:
    models = [settings.gemini_model, *settings.gemini_fallback_models.split(",")]
    return list(dict.fromkeys(model.strip() for model in models if model.strip()))


def answer_parts(payload: dict) -> str:
    candidates = payload.get("candidates") or []
    if not candidates:
        return ""
    parts = candidates[0].get("content", {}).get("parts", [])
    return "".join(part.get("text", "") for part in parts if not part.get("thought"))


def generate_stream(
    prompt: str,
    system: str | None = None,
    temperature: float = 0.2,
    metrics: RequestMetrics | None = None,
) -> Iterator[str]:
    body = build_body(prompt, system, temperature)
    last = LLMError("No Gemini model is configured")
    for index, model in enumerate(model_chain()):
        timeout = PRIMARY_TIMEOUT if index == 0 else FALLBACK_TIMEOUT
        path = f"/models/{quote(model, safe='')}:streamGenerateContent?alt=sse"
        produced = False
        finished = False
        if metrics and settings.gemini_api_key:
            metrics.provider_calls += 1
            metrics.model = model
            metrics.input_tokens = None
            metrics.output_tokens = None
        try:
            with open_url("POST", path, body, timeout, model) as resp:
                for line in resp:
                    if not line.startswith(b"data:"):
                        continue
                    data = line[5:].strip()
                    if not data or data == b"[DONE]":
                        continue
                    try:
                        event = json.loads(data)
                    except ValueError:
                        log.warning("Gemini returned a malformed stream event for %s", model)
                        continue
                    candidates = event.get("candidates") or []
                    if candidates and candidates[0].get("finishReason") == "STOP":
                        finished = True
                    if metrics and "usageMetadata" in event:
                        metrics.record_usage(model, event["usageMetadata"])
                    if event.get("error"):
                        raise LLMError("Gemini returned a streaming error", retryable=True)
                    text = answer_parts(event)
                    if text:
                        produced = True
                        yield text
            if produced:
                return
            last = LLMError("Gemini returned no answer", retryable=True)
        except (OSError, HTTPException, LLMError) as exc:
            log.info("Gemini stream ended with %s for %s", type(exc).__name__, model)
            if produced and finished:
                return
            if produced:
                raise LLMError("The connection to Gemini was interrupted. Please ask again.") from exc
            last = exc if isinstance(exc, LLMError) else LLMError("Could not reach Gemini", retryable=True)
            if not last.retryable:
                raise last
    raise last


def generate(
    prompt: str,
    system: str | None = None,
    temperature: float = 0.2,
    metrics: RequestMetrics | None = None,
) -> str:
    return "".join(generate_stream(prompt, system, temperature, metrics)).strip()
