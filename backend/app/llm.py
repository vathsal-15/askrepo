import json
import logging
import queue
import threading
import time
import urllib.error
import urllib.request

from .config import settings

BASE = "https://generativelanguage.googleapis.com/v1beta"
FALLBACK_MODELS = ["gemini-3.1-flash-lite", "gemini-3.6-flash"]
PRIMARY_TIMEOUT = 15
FALLBACK_TIMEOUT = 25
HEDGE_AFTER = 2.5
log = logging.getLogger("uvicorn.error")


class LLMError(Exception):
    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def map_http_error(exc: urllib.error.HTTPError, name: str) -> LLMError:
    if exc.code == 429:
        return LLMError(f"Free AI quota reached for {name}. Try again later.", retryable=True)
    if exc.code in (500, 502, 503, 504):
        return LLMError(f"{name} is busy right now (error {exc.code}). Try again in a moment.", retryable=True)
    if exc.code == 404:
        return LLMError(f"Model '{name}' not found.", retryable=True)
    if exc.code in (400, 401, 403):
        return LLMError("Gemini rejected the request. Check GEMINI_API_KEY and GEMINI_MODEL.")
    return LLMError(f"Gemini error {exc.code}")


def open_url(method: str, path: str, body: dict | None, timeout: float):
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
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        name = path.split("?")[0].split(":")[0].rsplit("/", 1)[-1]
        raise map_http_error(exc, name)
    except (urllib.error.URLError, TimeoutError):
        raise LLMError("Could not reach Gemini", retryable=True)


def request(method: str, path: str, body: dict | None = None, timeout: float = 40) -> dict:
    with open_url(method, path, body, timeout) as resp:
        try:
            return json.loads(resp.read().decode("utf-8"))
        except (TimeoutError, OSError):
            raise LLMError("Could not reach Gemini", retryable=True)


def list_models() -> list[str]:
    data = request("GET", "/models?pageSize=100")
    return [
        m["name"].removeprefix("models/")
        for m in data.get("models", [])
        if "generateContent" in m.get("supportedGenerationMethods", [])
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
    return list(dict.fromkeys([settings.gemini_model, *FALLBACK_MODELS]))


def generate(prompt: str, system: str | None = None, temperature: float = 0.2) -> str:
    body = build_body(prompt, system, temperature)
    last: LLMError | None = None
    for index, model in enumerate(model_chain()):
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


def stream_worker(index: int, model: str, body: dict, timeout: float, out: queue.Queue, stop: threading.Event) -> None:
    started = time.time()
    first = True
    produced = False
    try:
        with open_url("POST", f"/models/{model}:streamGenerateContent?alt=sse", body, timeout) as resp:
            for raw in resp:
                if stop.is_set():
                    return
                line = raw.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if not payload or payload == "[DONE]":
                    continue
                try:
                    parts = json.loads(payload)["candidates"][0]["content"]["parts"]
                except (ValueError, KeyError, IndexError, TypeError):
                    continue
                text = "".join(p.get("text", "") for p in parts)
                if text:
                    if first:
                        log.info("llm stream model=%s first_token=%.1fs", model, time.time() - started)
                        first = False
                    produced = True
                    out.put((index, "delta", text))
        out.put((index, "done", produced))
    except LLMError as exc:
        log.info("llm stream model=%s seconds=%.1f error=%s", model, time.time() - started, exc)
        out.put((index, "error", exc))
    except (TimeoutError, OSError):
        log.info("llm stream model=%s seconds=%.1f error=connection lost", model, time.time() - started)
        out.put((index, "error", LLMError("Could not reach Gemini", retryable=True)))


def generate_stream(prompt: str, system: str | None = None, temperature: float = 0.2):
    body = build_body(prompt, system, temperature)
    models = model_chain()
    out: queue.Queue = queue.Queue()
    stops = [threading.Event() for _ in models]
    started = 0
    finished: set[int] = set()
    winner: int | None = None
    last: LLMError | None = None

    def launch() -> None:
        nonlocal started
        index = started
        timeout = PRIMARY_TIMEOUT if index == 0 else FALLBACK_TIMEOUT
        threading.Thread(
            target=stream_worker,
            args=(index, models[index], body, timeout, out, stops[index]),
            daemon=True,
        ).start()
        started += 1

    launch()
    try:
        while True:
            wait = HEDGE_AFTER if winner is None and started < len(models) else None
            try:
                index, kind, value = out.get(timeout=wait)
            except queue.Empty:
                launch()
                continue
            if winner is not None and index != winner:
                continue
            if kind == "delta":
                if winner is None:
                    winner = index
                    for j, event in enumerate(stops):
                        if j != index:
                            event.set()
                yield value
                continue
            if kind == "done" and value:
                return
            if winner == index:
                raise LLMError("The connection to Gemini was interrupted. Please ask again.")
            finished.add(index)
            last = value if kind == "error" else LLMError("Gemini returned no answer", retryable=True)
            if not last.retryable:
                raise last
            if len(finished) == started:
                if started < len(models):
                    launch()
                else:
                    raise last
    finally:
        for event in stops:
            event.set()