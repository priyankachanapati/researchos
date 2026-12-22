"""Provider-abstracted LLM access for agents, with metering.

Agents depend on the `StructuredLLM` protocol, not on a vendor SDK. `ClaudeLLM` implements
it with Claude structured outputs (`beta.messages.parse` + a Pydantic schema), so agent
output arrives schema-validated. Every call — success, refusal or error — is reported to a
`Meter`, which persists it to `llm_calls` (tokens, latency, model, request id). That record
is the basis for cost and energy accounting (Phase 9) and for reproducibility.
"""

import hashlib
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar, cast

import anthropic
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LLMNotConfiguredError(RuntimeError):
    """No model credentials on this server; agent stages cannot run."""


class LLMCallError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True)
class CallRecord:
    agent: str
    purpose: str
    provider: str
    model: str
    prompt_hash: str
    latency_ms: int
    status: str  # ok | refused | error
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None
    request_id: str | None = None
    error: str | None = None


Meter = Callable[[CallRecord], Awaitable[None]]


class StructuredLLM(Protocol):
    model: str

    async def parse(
        self, *, schema: type[T], system: str, user: str, agent: str, purpose: str, meter: Meter
    ) -> T: ...


def prompt_hash(system: str, user: str, schema: type[BaseModel]) -> str:
    payload = json.dumps(
        {"system": system, "user": user, "schema": schema.model_json_schema()}, sort_keys=True
    )
    return hashlib.sha256(payload.encode()).hexdigest()[:32]


class ClaudeLLM:
    provider = "anthropic"

    def __init__(self, *, api_key: str, model: str, effort: str, timeout_s: float = 300.0) -> None:
        self._client = anthropic.AsyncAnthropic(api_key=api_key, timeout=timeout_s, max_retries=2)
        self.model = model
        self._effort = effort

    async def parse(
        self, *, schema: type[T], system: str, user: str, agent: str, purpose: str, meter: Meter
    ) -> T:
        started = time.perf_counter()
        phash = prompt_hash(system, user, schema)

        def record(status: str, **extra: Any) -> CallRecord:
            return CallRecord(
                agent=agent,
                purpose=purpose,
                provider=self.provider,
                model=extra.pop("model", self.model),
                prompt_hash=phash,
                latency_ms=round((time.perf_counter() - started) * 1000),
                status=status,
                **extra,
            )

        try:
            response = await self._client.beta.messages.parse(
                model=self.model,
                max_tokens=16000,
                system=system,
                messages=cast(Any, [{"role": "user", "content": user}]),
                output_format=schema,
                output_config=cast(Any, {"effort": self._effort}),
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except (anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.InternalServerError) as exc:
            await meter(record("error", error=type(exc).__name__))
            raise LLMCallError(
                f"Model temporarily unavailable ({type(exc).__name__})", retryable=True
            ) from exc
        except anthropic.APIStatusError as exc:
            await meter(record("error", error=f"{exc.status_code}: {exc.message}"[:500]))
            raise LLMCallError(
                f"Model request rejected ({exc.status_code})", retryable=exc.status_code >= 500
            ) from exc

        u = response.usage
        usage = {
            "input_tokens": u.input_tokens,
            "output_tokens": u.output_tokens,
            "cache_read_tokens": u.cache_read_input_tokens,
            "cache_creation_tokens": u.cache_creation_input_tokens,
            "request_id": getattr(response, "_request_id", None),
            "model": response.model,
        }
        if response.stop_reason == "refusal":
            await meter(record("refused", **usage))
            raise LLMCallError("The model declined this request.", retryable=False)
        parsed = response.parsed_output
        if parsed is None:
            await meter(
                record("error", error=f"no parsed output (stop_reason={response.stop_reason})", **usage)
            )
            raise LLMCallError("The model did not return a valid structured result.", retryable=True)
        await meter(record("ok", **usage))
        return parsed
