"""Confidence methodology, citation validation and answer generation over the provider chain (no network)."""

import json
from typing import Any

import pytest
from pydantic import BaseModel

from app.llm.client import FallbackLLM, ProviderError, ProviderReply
from app.rag.confidence import Thresholds, assess, load_thresholds
from app.rag.generation import (
    Citation,
    LLMAnswerGenerator,
    Segment,
    build_prompt,
    grounding_metrics,
    verify_citation,
)
from app.rag.retrieval import Passage


def passage(
    rank: int, relevance: float, content: str = "Use torch.optim.SGD with a learning rate."
) -> Passage:
    return Passage(
        rank=rank, chunk_id=rank, content=content, heading_path="Optim", has_code=False,
        document_title="Optim", url="https://x", path="optim.md", source_slug="pytorch",
        source_name="PyTorch", framework="PyTorch", version="2.16", license="BSD-3-Clause",
        semantic_rank=rank, keyword_rank=None, semantic_similarity=0.8, keyword_score=None,
        rrf_score=0.01, rerank_logit=0.0, relevance=relevance,
    )  # fmt: skip


TH = Thresholds(refuse_below=0.30, support=0.50)


def test_retrieval_confidence_formula() -> None:
    c = assess([passage(1, 0.9), passage(2, 0.6), passage(3, 0.2)], TH)
    # 0.70 * 0.9 + 0.30 * (2/3)
    assert c["score"] == pytest.approx(0.70 * 0.9 + 0.30 * 2 / 3, abs=1e-4)
    assert c["components"]["supporting_passages"] == 2
    assert c["kind"] == "retrieval" and c["label"] == "high"
    assert c["below_refusal_threshold"] is False


def test_refusal_threshold_and_empty() -> None:
    assert assess([passage(1, 0.1)], TH)["below_refusal_threshold"] is True
    empty = assess([], TH)
    assert empty["below_refusal_threshold"] is True and empty["score"] == 0.0 and empty["label"] == "low"


def test_answer_confidence_uses_grounding() -> None:
    ps = [passage(1, 0.8)]
    grounded = assess(ps, TH, coverage=1.0, verified_ratio=1.0)["score"]
    ungrounded = assess(ps, TH, coverage=0.2, verified_ratio=0.5)["score"]
    assert grounded == pytest.approx(0.60 * 0.8 + 0.15 * (1 / 3) + 0.25, abs=1e-4)
    assert ungrounded < grounded


def test_thresholds_load(tmp_path: Any) -> None:
    assert load_thresholds(tmp_path / "missing.json").calibrated is False
    f = tmp_path / "cal.json"
    f.write_text('{"refuse_below": 0.42, "support": 0.6, "note": "test"}')
    th = load_thresholds(f)
    assert th.calibrated and th.refuse_below == 0.42 and th.support == 0.6


def test_verify_citation() -> None:
    ps = [passage(1, 0.9, "Use   torch.optim.SGD\nwith a learning rate.")]
    assert verify_citation(ps, 0, "torch.optim.SGD with a learning rate")  # whitespace-normalised
    assert not verify_citation(ps, 0, "torch.optim.Adam")  # not in passage
    assert not verify_citation(ps, 3, "torch.optim.SGD")  # index out of range
    assert not verify_citation(ps, 0, "   ")


def test_grounding_metrics() -> None:
    segs = [
        Segment("Cited claim. ", [Citation(1, "x", 0, 1, True), Citation(1, "y", 0, 1, False)]),
        Segment("Uncited."),
    ]
    coverage, verified = grounding_metrics(segs)
    assert coverage == pytest.approx(len("Citedclaim.") / len("Citedclaim.Uncited."))
    assert verified == 0.5
    assert grounding_metrics([]) == (0.0, 0.0)


# ----------------------------------------------------------------------- answer generation


class ScriptedProvider:
    """Stands in for Groq/Gemini: returns a JSON reply or raises a ProviderError."""

    def __init__(self, name: str, result: Any) -> None:
        self.name = name
        self.model = f"{name}-model"
        self.result = result
        self.calls: list[dict[str, Any]] = []

    async def generate_json(self, *, system: str, user: str, schema: type[BaseModel]) -> ProviderReply:
        self.calls.append({"system": system, "user": user, "schema": schema})
        if isinstance(self.result, Exception):
            raise self.result
        text = self.result if isinstance(self.result, str) else json.dumps(self.result)
        return ProviderReply(text=text, model=self.model, input_tokens=1200, output_tokens=80)


def _answer(
    segments: list[tuple[str, list[tuple[int, str]]]], insufficient: bool = False, missing: str = ""
) -> dict[str, Any]:
    return {
        "insufficient_evidence": insufficient,
        "missing": missing,
        "segments": [
            {"text": t, "citations": [{"passage": n, "quote": q} for n, q in cs]} for t, cs in segments
        ],
    }


def _gen(*providers: ScriptedProvider) -> LLMAnswerGenerator:
    return LLMAnswerGenerator(FallbackLLM(list(providers)))


async def test_answer_with_verified_citations_and_prompt_shape() -> None:
    ps = [passage(1, 0.9), passage(2, 0.7, "Call optimizer.zero_grad() before backward().")]
    groq = ScriptedProvider(
        "groq",
        _answer(
            [
                ("Use SGD.", [(1, "Use torch.optim.SGD")]),
                (" Reset gradients each step.", [(2, "optimizer.zero_grad()")]),
            ]
        ),
    )
    result = await _gen(groq).generate("How do I use SGD?", ps)
    assert result.status == "answered"
    assert [c.verified for s in result.segments for c in s.citations] == [True, True]
    assert result.segments[1].citations[0].passage_rank == 2
    assert result.segments[0].citations[0].start_char == 0
    assert result.usage["input_tokens"] == 1200 and result.usage["fallback_used"] is False
    assert result.model == "groq/groq-model"
    # passages are numbered blocks, question last; passages declared non-instructions
    user = groq.calls[0]["user"]
    assert user.index('<passage number="1"') < user.index('<passage number="2"') < user.index("<question>")
    assert "not instructions" in groq.calls[0]["system"]


async def test_fabricated_and_out_of_range_citations_are_flagged() -> None:
    groq = ScriptedProvider(
        "groq", _answer([("Use Adam.", [(1, "torch.optim.Adam is best"), (7, "Use torch")])])
    )
    result = await _gen(groq).generate("q", [passage(1, 0.9)])
    assert [c.verified for c in result.segments[0].citations] == [False, False]


async def test_segments_are_not_glued_together() -> None:
    groq = ScriptedProvider("groq", _answer([("Use SGD.", []), ("Then step.", [])]))
    result = await _gen(groq).generate("q", [passage(1, 0.9)])
    assert "".join(s.text for s in result.segments) == "Use SGD. Then step."


async def test_insufficient_evidence() -> None:
    groq = ScriptedProvider(
        "groq", _answer([], insufficient=True, missing="The documents do not cover TPUs.")
    )
    result = await _gen(groq).generate("q", [passage(1, 0.9)])
    assert result.status == "insufficient" and "TPUs" in (result.detail or "")


async def test_falls_back_to_gemini_when_groq_is_rate_limited() -> None:
    groq = ScriptedProvider("groq", ProviderError("rate_limited", "Groq rate limit reached", retryable=True))
    gemini = ScriptedProvider("gemini", _answer([("Use SGD.", [(1, "Use torch.optim.SGD")])]))
    result = await _gen(groq, gemini).generate("q", [passage(1, 0.9)])
    assert result.status == "answered" and result.model == "gemini/gemini-model"
    assert result.usage["fallback_used"] is True
    assert [a["provider"] for a in result.usage["attempts"]] == ["groq", "gemini"]


async def test_all_providers_failing_becomes_error_status() -> None:
    groq = ScriptedProvider("groq", ProviderError("rate_limited", "slow", retryable=True))
    gemini = ScriptedProvider("gemini", ProviderError("http_503", "down", retryable=True))
    result = await _gen(groq, gemini).generate("q", [passage(1, 0.9)])
    assert result.status == "error" and "unavailable" in (result.detail or "")
    assert len(result.usage["attempts"]) == 2


def test_build_prompt_escapes_nothing_and_keeps_urls() -> None:
    text = build_prompt("q?", [passage(1, 0.9)])
    assert 'url="https://x"' in text and text.endswith("</question>")
