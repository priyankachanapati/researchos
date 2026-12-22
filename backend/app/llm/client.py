"""Provider-abstracted LLM access for agents and the knowledge base, with fallback and metering.

Callers depend on the `StructuredLLM` protocol: give it a Pydantic schema, get back a
validated instance. `FallbackLLM` implements it over an ordered list of providers
(Groq first, then Gemini). Each provider is asked for JSON constrained by the schema;
the reply is then validated with Pydantic, so a malformed reply never reaches an agent.

Fallback policy: any failure of a provider (rate limit, timeout, connection error,
server error, rejected request, schema-invalid output) moves on to the next provider.
When every provider fails, `LLMCallError.retryable` says whether a later retry could
help (true if any failure was transient), and the job queue retries with backoff.

Every attempt, successful or not, is reported to a `Meter`, which persists it to
`llm_calls` with its provider, so fallbacks are visible and token use can be accounted.
"""

import copy
import hashlib
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

logger = logging.getLogger("researchos.llm")

T = TypeVar("T", bound=BaseModel)


class LLMNotConfiguredError(RuntimeError):
    """No model credentials on this server; agent stages cannot run."""


class LLMCallError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


class ProviderError(RuntimeError):
    """One provider failed one attempt. `kind` is recorded; `retryable` means transient."""

    def __init__(self, kind: str, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.kind = kind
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


async def null_meter(_: CallRecord) -> None:
    return None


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


# ----------------------------------------------------------------------------- JSON Schema

# Keywords dropped from the schema sent to providers. Constraints are still enforced by
# Pydantic on the reply; providers' structured-output modes support only a subset.
_DROP_KEYS = {
    "title",
    "default",
    "examples",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
    "pattern",
    "format",
}


def provider_schema(model: type[BaseModel], *, closed_objects: bool = True) -> dict[str, Any]:
    """Self-contained JSON Schema for structured-output APIs: `$ref`s inlined, every
    property required, and (optionally) `additionalProperties: false` on objects."""
    raw = model.model_json_schema()
    defs = raw.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(x) for x in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            target = defs[node["$ref"].rsplit("/", 1)[-1]]
            merged = {**copy.deepcopy(target), **{k: v for k, v in node.items() if k != "$ref"}}
            return walk(merged)
        out = {k: walk(v) for k, v in node.items() if k not in _DROP_KEYS and k != "properties"}
        if isinstance(node.get("properties"), dict):
            # Property *names* are data, not keywords: never filter them.
            out["properties"] = {name: walk(sub) for name, sub in node["properties"].items()}
        if out.get("type") == "object" and "properties" in out:
            out["required"] = list(out["properties"])
            if closed_objects:
                out["additionalProperties"] = False
        return out

    schema: dict[str, Any] = walk(raw)
    return schema


_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)


def _strip_fence(text: str) -> str:
    m = _FENCE.match(text)
    return m.group(1) if m else text


# ----------------------------------------------------------------------------- providers


@dataclass
class ProviderReply:
    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    request_id: str | None = None


class Provider(Protocol):
    name: str
    model: str

    async def generate_json(self, *, system: str, user: str, schema: type[BaseModel]) -> ProviderReply: ...


class GroqProvider:
    """Groq chat completions with `json_schema` structured outputs (strict mode)."""

    name = "groq"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_s: float,
        max_output_tokens: int,
        reasoning_effort: str | None,
        client: Any = None,
    ) -> None:
        if client is None:
            import groq

            client = groq.AsyncGroq(api_key=api_key, timeout=timeout_s, max_retries=1)
        self._client = client
        self.model = model
        self._max_tokens = max_output_tokens
        self._effort = reasoning_effort

    async def generate_json(self, *, system: str, user: str, schema: type[BaseModel]) -> ProviderReply:
        import groq

        extra: dict[str, Any] = {}
        if self._effort and self.model.startswith("openai/gpt-oss"):
            extra = {"reasoning_effort": self._effort, "include_reasoning": False}
        try:
            resp = await self._client.chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": schema.__name__,
                        "schema": provider_schema(schema),
                        "strict": True,
                    },
                },
                max_completion_tokens=self._max_tokens,
                temperature=0.2,
                **extra,
            )
        except groq.RateLimitError as exc:
            raise ProviderError("rate_limited", "Groq rate limit reached", retryable=True) from exc
        except groq.APITimeoutError as exc:
            raise ProviderError("timeout", "Groq request timed out", retryable=True) from exc
        except groq.APIConnectionError as exc:
            raise ProviderError("connection", "Could not reach Groq", retryable=True) from exc
        except (groq.AuthenticationError, groq.PermissionDeniedError) as exc:
            raise ProviderError("auth", "Groq rejected the API key", retryable=False) from exc
        except groq.APIStatusError as exc:
            body = str(getattr(exc, "body", "") or exc.message)
            if exc.status_code == 400 and "json_validate_failed" in body:
                raise ProviderError(
                    "invalid_output", "Groq output did not match the schema", retryable=True
                ) from exc
            raise ProviderError(
                f"http_{exc.status_code}",
                f"Groq returned an error ({exc.status_code}): {body[:300]}",
                retryable=exc.status_code >= 500,
            ) from exc

        choice = resp.choices[0]
        usage = getattr(resp, "usage", None)
        return ProviderReply(
            text=choice.message.content or "",
            model=getattr(resp, "model", None) or self.model,
            input_tokens=getattr(usage, "prompt_tokens", None),
            output_tokens=getattr(usage, "completion_tokens", None),
            request_id=getattr(resp, "id", None),
        )


class GeminiProvider:
    """Gemini `generate_content` with a JSON response schema."""

    name = "gemini"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_s: float,
        max_output_tokens: int,
        thinking_level: str | None = None,
        client: Any = None,
    ) -> None:
        if client is None:
            from google import genai
            from google.genai import types

            client = genai.Client(
                api_key=api_key, http_options=types.HttpOptions(timeout=int(timeout_s * 1000))
            )
        self._client = client
        self.model = model
        self._max_tokens = max_output_tokens
        self._thinking = thinking_level

    async def generate_json(self, *, system: str, user: str, schema: type[BaseModel]) -> ProviderReply:
        from google.genai import errors, types

        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_json_schema=provider_schema(schema, closed_objects=False),
            max_output_tokens=self._max_tokens,
            temperature=0.2,
            # Lower thinking keeps the fallback fast; long default thinking ran into server deadlines.
            thinking_config=(
                types.ThinkingConfig(thinking_level=self._thinking.upper()) if self._thinking else None
            ),
        )
        try:
            resp = await self._client.aio.models.generate_content(
                model=self.model, contents=user, config=config
            )
        except errors.APIError as exc:
            code = int(getattr(exc, "code", 0) or 0)
            msg = str(getattr(exc, "message", "") or exc)[:300]
            if code == 429:
                raise ProviderError(
                    "rate_limited", "Gemini rate limit or quota reached", retryable=True
                ) from exc
            if code in (401, 403):
                raise ProviderError("auth", "Gemini rejected the API key", retryable=False) from exc
            raise ProviderError(
                f"http_{code}",
                f"Gemini returned an error ({code}): {msg}",
                retryable=code >= 500 or code == 0,
            ) from exc
        except TimeoutError as exc:
            raise ProviderError("timeout", "Gemini request timed out", retryable=True) from exc
        except Exception as exc:  # transport errors from the SDK's HTTP client
            raise ProviderError(
                "connection", f"Could not reach Gemini ({type(exc).__name__})", retryable=True
            ) from exc

        candidates = resp.candidates or []
        finish = str(candidates[0].finish_reason) if candidates and candidates[0].finish_reason else ""
        if not candidates or "SAFETY" in finish or "PROHIBITED" in finish:
            raise ProviderError(
                "refused", f"Gemini returned no answer ({finish or 'blocked'})", retryable=False
            )
        usage = resp.usage_metadata
        return ProviderReply(
            text=resp.text or "",
            model=getattr(resp, "model_version", None) or self.model,
            input_tokens=getattr(usage, "prompt_token_count", None),
            output_tokens=getattr(usage, "candidates_token_count", None),
            request_id=getattr(resp, "response_id", None),
        )


# ----------------------------------------------------------------------------- fallback chain


class FallbackLLM:
    """Tries providers in order; validates every reply against the schema."""

    def __init__(self, providers: Sequence[Provider]) -> None:
        if not providers:
            raise ValueError("at least one provider is required")
        self.providers = list(providers)
        self.model = " → ".join(f"{p.name}/{p.model}" for p in self.providers)

    async def parse(
        self, *, schema: type[T], system: str, user: str, agent: str, purpose: str, meter: Meter
    ) -> T:
        phash = prompt_hash(system, user, schema)
        failures: list[ProviderError] = []
        for provider in self.providers:
            started = time.perf_counter()

            def record(status: str, model: str = provider.model, **extra: Any) -> CallRecord:
                return CallRecord(
                    agent=agent,
                    purpose=purpose,
                    provider=provider.name,  # noqa: B023 - used before the loop advances
                    model=model,
                    prompt_hash=phash,
                    latency_ms=round((time.perf_counter() - started) * 1000),  # noqa: B023
                    status=status,
                    **extra,
                )

            try:
                reply = await provider.generate_json(system=system, user=user, schema=schema)
            except ProviderError as exc:
                failures.append(exc)
                await meter(
                    record("refused" if exc.kind == "refused" else "error", error=f"{exc.kind}: {exc}"[:500])
                )
                logger.warning(
                    "%s failed (%s); %s",
                    provider.name,
                    exc.kind,
                    "falling back" if provider is not self.providers[-1] else "no fallback left",
                )
                continue

            usage = {
                "input_tokens": reply.input_tokens,
                "output_tokens": reply.output_tokens,
                "request_id": reply.request_id,
            }
            try:
                parsed = schema.model_validate_json(_strip_fence(reply.text))
            except ValidationError as exc:
                err = ProviderError(
                    "invalid_output", f"{provider.name} output did not match the schema", retryable=True
                )
                failures.append(err)
                detail = f"invalid_output: {exc.error_count()} validation error(s)"
                await meter(record("error", model=reply.model, error=detail, **usage))
                continue
            await meter(record("ok", model=reply.model, **usage))
            return parsed

        summary = "; ".join(f"{p.name}: {f}" for p, f in zip(self.providers, failures, strict=False))
        raise LLMCallError(
            f"All model providers failed ({summary})", retryable=any(f.retryable for f in failures)
        )


def llm_from_keys(
    *,
    groq_api_key: str | None,
    gemini_api_key: str | None,
    primary_model: str,
    fallback_model: str,
    timeout_s: float,
    max_output_tokens: int,
    reasoning_effort: str | None,
    fallback_thinking: str | None = None,
) -> FallbackLLM | None:
    providers: list[Provider] = []
    if groq_api_key:
        providers.append(
            GroqProvider(
                api_key=groq_api_key,
                model=primary_model,
                timeout_s=timeout_s,
                max_output_tokens=max_output_tokens,
                reasoning_effort=reasoning_effort,
            )
        )
    if gemini_api_key:
        providers.append(
            GeminiProvider(
                api_key=gemini_api_key,
                model=fallback_model,
                timeout_s=timeout_s,
                max_output_tokens=max_output_tokens,
            )
        )
    return FallbackLLM(providers) if providers else None
