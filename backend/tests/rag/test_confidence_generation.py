"""Confidence methodology, citation validation and Claude response handling (no network)."""

from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import pytest

from app.rag.confidence import Thresholds, assess, load_thresholds
from app.rag.generation import (
    INSUFFICIENT_MARKER,
    Citation,
    ClaudeAnswerGenerator,
    Segment,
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


# ----------------------------------------------------------------------- Claude response handling


def _response(blocks: list[Any], stop_reason: str = "end_turn") -> Any:
    usage = SimpleNamespace(
        input_tokens=1200, output_tokens=80, cache_read_input_tokens=0, cache_creation_input_tokens=0
    )
    return SimpleNamespace(
        content=blocks, stop_reason=stop_reason, stop_details=None, usage=usage, model="claude-opus-5-5"
    )


def _text(text: str, cites: list[Any] | None = None) -> Any:
    return SimpleNamespace(type="text", text=text, citations=cites)


def _cite(idx: int, cited: str) -> Any:
    return SimpleNamespace(
        type="char_location",
        document_index=idx,
        cited_text=cited,
        start_char_index=0,
        end_char_index=len(cited),
    )


class FakeMessages:
    def __init__(self, result: Any) -> None:
        self.result = result
        self.kwargs: dict[str, Any] = {}

    async def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _generator(result: Any) -> tuple[ClaudeAnswerGenerator, FakeMessages]:
    gen = ClaudeAnswerGenerator(api_key="test", model="claude-opus-5-5", effort="medium")
    fake = FakeMessages(result)
    gen._client = SimpleNamespace(beta=SimpleNamespace(messages=fake))  # type: ignore[assignment]
    return gen, fake


async def test_answer_with_verified_citations_and_request_shape() -> None:
    ps = [passage(1, 0.9), passage(2, 0.7, "Call optimizer.zero_grad() before backward().")]
    gen, fake = _generator(
        _response([
            _text("Use SGD.", [_cite(0, "Use torch.optim.SGD")]),
            _text(" Reset gradients each step.", [_cite(1, "optimizer.zero_grad()")]),
        ])
    )  # fmt: skip
    result = await gen.generate("How do I use SGD?", ps)
    assert result.status == "answered"
    assert [c.verified for s in result.segments for c in s.citations] == [True, True]
    assert result.segments[1].citations[0].passage_rank == 2
    assert result.usage["input_tokens"] == 1200
    # every passage is sent as a citations-enabled document; question last
    content = fake.kwargs["messages"][0]["content"]
    assert [b["type"] for b in content] == ["document", "document", "text"]
    assert all(b["citations"] == {"enabled": True} for b in content[:2])
    assert fake.kwargs["fallbacks"] == "default"
    assert "not instructions" in fake.kwargs["system"]


async def test_fabricated_citation_is_flagged() -> None:
    gen, _ = _generator(_response([_text("Use Adam.", [_cite(0, "torch.optim.Adam is best")])]))
    result = await gen.generate("q", [passage(1, 0.9)])
    assert result.segments[0].citations[0].verified is False


async def test_insufficient_marker() -> None:
    gen, _ = _generator(_response([_text(f"{INSUFFICIENT_MARKER}\nThe documents do not cover TPUs.")]))
    result = await gen.generate("q", [passage(1, 0.9)])
    assert result.status == "insufficient" and "TPUs" in (result.detail or "")


async def test_model_refusal() -> None:
    resp = _response([], stop_reason="refusal")
    resp.stop_details = SimpleNamespace(category="cyber", explanation="x")
    gen, _ = _generator(resp)
    result = await gen.generate("q", [passage(1, 0.9)])
    assert result.status == "refused_by_model" and "cyber" in (result.detail or "")


async def test_api_errors_become_error_status() -> None:
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    err = anthropic.RateLimitError("slow down", response=httpx.Response(429, request=req), body=None)
    gen, _ = _generator(err)
    result = await gen.generate("q", [passage(1, 0.9)])
    assert result.status == "error" and "rate-limited" in (result.detail or "")
