import logging
from dataclasses import dataclass, field
from time import perf_counter

from .config import settings

log = logging.getLogger("uvicorn.error")


@dataclass
class RequestMetrics:
    endpoint: str
    repo_id: int
    started: float = field(default_factory=perf_counter)
    provider_calls: int = 0
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None

    def record_usage(self, model: str, usage: dict) -> None:
        self.model = model
        self.input_tokens = usage.get("promptTokenCount")
        if "candidatesTokenCount" in usage:
            self.output_tokens = usage["candidatesTokenCount"] + usage.get("thoughtsTokenCount", 0)

    def report(self, outcome: str) -> None:
        rates = settings.gemini_prices.get(self.model or "")
        cost = None
        if self.provider_calls == 0:
            cost = 0.0
        elif rates and self.input_tokens is not None and self.output_tokens is not None:
            cost = (self.input_tokens * rates[0] + self.output_tokens * rates[1]) / 1_000_000
        log.info(
            "ask endpoint=%s repo_id=%s outcome=%s latency_ms=%.0f provider_calls=%d model=%s "
            "input_tokens=%s output_tokens=%s estimated_usd=%s",
            self.endpoint, self.repo_id, outcome, (perf_counter() - self.started) * 1000,
            self.provider_calls, self.model, self.input_tokens, self.output_tokens, cost,
        )
