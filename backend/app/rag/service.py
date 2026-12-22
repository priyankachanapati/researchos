"""Knowledge-base service: retrieval → refusal gate → grounded generation → validation."""

import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from anyio import to_thread

from app.core.config import Settings
from app.rag.confidence import Thresholds, assess, load_thresholds
from app.rag.generation import AnswerGenerator, ClaudeAnswerGenerator, GenerationResult, grounding_metrics
from app.rag.models import Embedder, Reranker, default_embedder, default_reranker
from app.rag.retrieval import RetrievalResult, retrieve

REFUSAL_NO_EVIDENCE = (
    "The knowledge base does not contain documentation relevant enough to answer this reliably."
)


@dataclass
class AskOutcome:
    status: str  # answered | refused | retrieval_only | error
    refusal_reason: str | None
    retrieval: RetrievalResult
    confidence: dict[str, Any]
    generation: GenerationResult | None


class KnowledgeService:
    """Holds the (lazily loaded) models; one instance per API process."""

    def __init__(
        self,
        *,
        embedder: Embedder | None = None,
        reranker: Reranker | None = None,
        generator: AnswerGenerator | None = None,
        thresholds: Thresholds | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._embedder = embedder
        self._reranker = reranker
        self._settings = settings
        self.generator = generator
        if generator is None and settings is not None and settings.anthropic_api_key is not None:
            self.generator = ClaudeAnswerGenerator(
                api_key=settings.anthropic_api_key.get_secret_value(),
                model=settings.kb_answer_model,
                effort=settings.kb_answer_effort,
            )
        self.thresholds = thresholds or load_thresholds()

    @property
    def generation_enabled(self) -> bool:
        return self.generator is not None

    async def models(self) -> tuple[Embedder, Reranker]:
        if self._embedder is None or self._reranker is None:
            assert self._settings is not None
            cache = str(self._settings.model_cache_dir)
            self._embedder = self._embedder or await to_thread.run_sync(default_embedder, cache)
            model = self._settings.kb_rerank_model
            self._reranker = self._reranker or await to_thread.run_sync(default_reranker, cache, model)
        return self._embedder, self._reranker

    async def search(
        self, session: Any, query: str, sources: Sequence[str] | None, top_k: int
    ) -> RetrievalResult:
        embedder, reranker = await self.models()
        return await retrieve(
            session, query=query, embedder=embedder, reranker=reranker, sources=sources, top_k=top_k
        )

    async def answer(self, query: str, retrieval: RetrievalResult) -> AskOutcome:
        th = self.thresholds
        passages = retrieval.passages
        base = assess(passages, th)
        if not passages or base["below_refusal_threshold"]:
            return AskOutcome("refused", REFUSAL_NO_EVIDENCE, retrieval, base, None)
        if self.generator is None:
            return AskOutcome("retrieval_only", None, retrieval, base, None)

        gen = await self.generator.generate(query, passages)
        if gen.status == "answered":
            coverage, verified = grounding_metrics(gen.segments)
            conf = assess(passages, th, coverage=coverage, verified_ratio=verified)
            return AskOutcome("answered", None, retrieval, conf, gen)
        if gen.status == "insufficient":
            reason = "The answer model found the retrieved documentation insufficient to answer"
            reason += f": {gen.detail}" if gen.detail else "."
            return AskOutcome("refused", reason, retrieval, base, gen)
        if gen.status == "refused_by_model":
            return AskOutcome("refused", gen.detail, retrieval, base, gen)
        return AskOutcome("error", gen.detail, retrieval, base, gen)


def elapsed_ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)
