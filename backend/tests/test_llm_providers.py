"""Groq → Gemini provider chain: request shape, error mapping, fallback and metering (no network)."""

from types import SimpleNamespace
from typing import Any, Literal

import groq
import httpx
import pytest
from google.genai import errors as genai_errors
from pydantic import BaseModel

from app.core.config import Settings, build_llm
from app.llm.client import (
    CallRecord,
    FallbackLLM,
    GeminiProvider,
    GroqProvider,
    LLMCallError,
    ProviderError,
    ProviderReply,
    provider_schema,
)


class Item(BaseModel):
    name: str
    kind: Literal["a", "b"]


class Payload(BaseModel):
    title: str
    items: list[Item]
    note: str | None


GOOD = '{"title": "t", "items": [{"name": "x", "kind": "a"}], "note": null}'


class Scripted:
    def __init__(self, name: str, result: Any) -> None:
        self.name = name
        self.model = f"{name}-m"
        self.result = result
        self.calls = 0

    async def generate_json(self, *, system: str, user: str, schema: type[BaseModel]) -> ProviderReply:
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return ProviderReply(text=self.result, model=self.model, input_tokens=10, output_tokens=5)


async def _parse(llm: FallbackLLM) -> tuple[Any, list[CallRecord]]:
    records: list[CallRecord] = []

    async def meter(r: CallRecord) -> None:
        records.append(r)

    try:
        out: Any = await llm.parse(schema=Payload, system="s", user="u", agent="a", purpose="p", meter=meter)
    except LLMCallError as exc:
        out = exc
    return out, records


# ----------------------------------------------------------------------------- schema


def test_provider_schema_is_self_contained_and_closed() -> None:
    schema = provider_schema(Payload)
    assert "$defs" not in str(schema) and "$ref" not in str(schema)
    assert schema["required"] == ["title", "items", "note"] and schema["additionalProperties"] is False
    item = schema["properties"]["items"]["items"]
    assert item["required"] == ["name", "kind"] and item["additionalProperties"] is False
    assert "title" not in item  # schema titles dropped
    assert "additionalProperties" not in provider_schema(Payload, closed_objects=False)


# ----------------------------------------------------------------------------- fallback chain


async def test_primary_success_uses_one_call() -> None:
    groq_p, gemini_p = Scripted("groq", GOOD), Scripted("gemini", GOOD)
    out, records = await _parse(FallbackLLM([groq_p, gemini_p]))
    assert isinstance(out, Payload) and out.items[0].kind == "a"
    assert gemini_p.calls == 0
    assert [(r.provider, r.status) for r in records] == [("groq", "ok")]
    assert records[0].input_tokens == 10 and len(records[0].prompt_hash) == 32


@pytest.mark.parametrize(
    "failure",
    [
        ProviderError("rate_limited", "429", retryable=True),
        ProviderError("http_503", "down", retryable=True),
        ProviderError("timeout", "slow", retryable=True),
        ProviderError("http_400", "bad", retryable=False),
    ],
)
async def test_falls_back_to_gemini_on_any_groq_failure(failure: ProviderError) -> None:
    out, records = await _parse(FallbackLLM([Scripted("groq", failure), Scripted("gemini", GOOD)]))
    assert isinstance(out, Payload)
    assert [(r.provider, r.status) for r in records] == [("groq", "error"), ("gemini", "ok")]
    assert records[0].error and records[0].error.startswith(failure.kind)


async def test_schema_invalid_output_falls_back() -> None:
    bad = '{"title": "t", "items": [{"name": "x", "kind": "zzz"}], "note": null}'
    out, records = await _parse(FallbackLLM([Scripted("groq", bad), Scripted("gemini", GOOD)]))
    assert isinstance(out, Payload)
    assert records[0].status == "error" and "invalid_output" in (records[0].error or "")


async def test_fenced_json_is_accepted() -> None:
    out, _ = await _parse(FallbackLLM([Scripted("gemini", f"```json\n{GOOD}\n```")]))
    assert isinstance(out, Payload)


async def test_all_transient_failures_are_retryable() -> None:
    llm = FallbackLLM(
        [Scripted("groq", ProviderError("rate_limited", "x", retryable=True)), Scripted("gemini", "not json")]
    )
    out, records = await _parse(llm)
    assert isinstance(out, LLMCallError) and out.retryable is True
    assert "groq" in str(out) and "gemini" in str(out) and len(records) == 2


async def test_auth_failures_everywhere_are_permanent() -> None:
    llm = FallbackLLM(
        [
            Scripted("groq", ProviderError("auth", "bad key", retryable=False)),
            Scripted("gemini", ProviderError("auth", "bad key", retryable=False)),
        ]
    )
    out, _ = await _parse(llm)
    assert isinstance(out, LLMCallError) and out.retryable is False


def test_build_llm_from_settings() -> None:
    base: dict[str, Any] = {
        "_env_file": None,
        "database_url": "postgresql+psycopg://u@h/d",
        "clerk_issuer": "https://x",
    }
    assert build_llm(Settings(**base)) is None
    only_gemini = build_llm(Settings(**base, gemini_api_key="g"))
    assert only_gemini is not None and [p.name for p in only_gemini.providers] == ["gemini"]
    both = build_llm(Settings(**base, groq_api_key="k", gemini_api_key="g"))
    assert both is not None and [p.name for p in both.providers] == ["groq", "gemini"]
    assert both.model == "groq/openai/gpt-oss-120b → gemini/gemini-3.5-flash-lite"


# ----------------------------------------------------------------------------- Groq adapter


class FakeGroqCompletions:
    def __init__(self, result: Any) -> None:
        self.result = result
        self.kwargs: dict[str, Any] = {}

    async def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _groq(result: Any) -> tuple[GroqProvider, FakeGroqCompletions]:
    fake = FakeGroqCompletions(result)
    client = SimpleNamespace(chat=SimpleNamespace(completions=fake))
    provider = GroqProvider(
        api_key="k",
        model="openai/gpt-oss-120b",
        timeout_s=10,
        max_output_tokens=4096,
        reasoning_effort="medium",
        client=client,
    )
    return provider, fake


def _groq_response(text: str) -> Any:
    return SimpleNamespace(
        id="req-1",
        model="openai/gpt-oss-120b",
        choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
        usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20),
    )


def _http_error(cls: type[groq.APIStatusError], code: int, body: Any = None) -> groq.APIStatusError:
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return cls("err", response=httpx.Response(code, request=req), body=body)


async def test_groq_request_uses_strict_json_schema() -> None:
    provider, fake = _groq(_groq_response(GOOD))
    reply = await provider.generate_json(system="sys", user="usr", schema=Payload)
    assert reply.text == GOOD and reply.input_tokens == 100 and reply.request_id == "req-1"
    rf = fake.kwargs["response_format"]
    assert rf["type"] == "json_schema" and rf["json_schema"]["strict"] is True
    assert (
        rf["json_schema"]["name"] == "Payload"
        and rf["json_schema"]["schema"]["additionalProperties"] is False
    )
    assert fake.kwargs["messages"][0] == {"role": "system", "content": "sys"}
    assert fake.kwargs["reasoning_effort"] == "medium" and fake.kwargs["include_reasoning"] is False


@pytest.mark.parametrize(
    ("error", "kind", "retryable"),
    [
        (_http_error(groq.RateLimitError, 429), "rate_limited", True),
        (_http_error(groq.InternalServerError, 503), "http_503", True),
        (_http_error(groq.AuthenticationError, 401), "auth", False),
        (
            _http_error(groq.BadRequestError, 400, {"error": {"code": "json_validate_failed"}}),
            "invalid_output",
            True,
        ),
        (_http_error(groq.BadRequestError, 400, {"error": {"code": "model_not_found"}}), "http_400", False),
        (groq.APITimeoutError(httpx.Request("POST", "https://api.groq.com")), "timeout", True),
    ],
)
async def test_groq_errors_are_classified(error: Exception, kind: str, retryable: bool) -> None:
    provider, _ = _groq(error)
    with pytest.raises(ProviderError) as info:
        await provider.generate_json(system="s", user="u", schema=Payload)
    assert info.value.kind == kind and info.value.retryable is retryable


# ----------------------------------------------------------------------------- Gemini adapter


class FakeGeminiModels:
    def __init__(self, result: Any) -> None:
        self.result = result
        self.kwargs: dict[str, Any] = {}

    async def generate_content(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _gemini(result: Any) -> tuple[GeminiProvider, FakeGeminiModels]:
    fake = FakeGeminiModels(result)
    client = SimpleNamespace(aio=SimpleNamespace(models=fake))
    return GeminiProvider(
        api_key="g", model="gemini-3.5-flash-lite", timeout_s=10, max_output_tokens=4096, client=client
    ), fake


def _gemini_response(text: str, finish: str = "STOP") -> Any:
    return SimpleNamespace(
        text=text,
        candidates=[SimpleNamespace(finish_reason=finish)],
        usage_metadata=SimpleNamespace(prompt_token_count=90, candidates_token_count=30),
        model_version="gemini-3.5-flash-lite",
        response_id="r-9",
    )


async def test_gemini_request_uses_json_schema() -> None:
    provider, fake = _gemini(_gemini_response(GOOD))
    reply = await provider.generate_json(system="sys", user="usr", schema=Payload)
    assert reply.output_tokens == 30 and reply.model == "gemini-3.5-flash-lite"
    config = fake.kwargs["config"]
    assert config.response_mime_type == "application/json" and config.system_instruction == "sys"
    assert config.response_json_schema["required"] == ["title", "items", "note"]
    assert fake.kwargs["contents"] == "usr"


@pytest.mark.parametrize(
    ("code", "kind", "retryable"),
    [(429, "rate_limited", True), (500, "http_500", True), (403, "auth", False), (400, "http_400", False)],
)
async def test_gemini_errors_are_classified(code: int, kind: str, retryable: bool) -> None:
    provider, _ = _gemini(genai_errors.APIError(code, {"error": {"message": "x", "status": "S"}}))
    with pytest.raises(ProviderError) as info:
        await provider.generate_json(system="s", user="u", schema=Payload)
    assert info.value.kind == kind and info.value.retryable is retryable


async def test_gemini_safety_block_is_a_refusal() -> None:
    provider, _ = _gemini(_gemini_response("", finish="SAFETY"))
    with pytest.raises(ProviderError) as info:
        await provider.generate_json(system="s", user="u", schema=Payload)
    assert info.value.kind == "refused" and info.value.retryable is False
