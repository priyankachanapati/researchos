"""Hybrid retrieval + cross-encoder reranking over the software KB.

1. Embed the query (bge-small, with the retrieval instruction prefix).
2. `kb_hybrid_search` (SQL): top-60 semantic (HNSW cosine) + top-60 keyword
   (Postgres full-text, ts_rank_cd) candidates fused by Reciprocal Rank Fusion, keep 30.
3. Rerank those 30 with the cross-encoder; relevance = sigmoid(logit).
4. Return the top-k passages with every intermediate score, so the UI and the
   evaluation can show exactly why a passage was retrieved.
"""

import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass

from anyio import to_thread
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.rag.models import Embedder, Reranker, sigmoid, vector_literal

CANDIDATES = 30
CANDIDATE_POOL = 60
RRF_K = 60
RERANK_CHARS = 2000


@dataclass
class Passage:
    rank: int
    chunk_id: int
    content: str
    heading_path: str
    has_code: bool
    document_title: str
    url: str
    path: str
    source_slug: str
    source_name: str
    framework: str
    version: str
    license: str
    semantic_rank: int | None
    keyword_rank: int | None
    semantic_similarity: float | None
    keyword_score: float | None
    rrf_score: float
    rerank_logit: float
    relevance: float

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class RetrievalResult:
    passages: list[Passage]
    candidates_considered: int
    timings_ms: dict[str, int]


async def retrieve(
    session: AsyncSession,
    *,
    query: str,
    embedder: Embedder,
    reranker: Reranker | None,
    sources: Sequence[str] | None = None,
    top_k: int = 8,
) -> RetrievalResult:
    t0 = time.perf_counter()
    q_vec = await to_thread.run_sync(embedder.embed_query, query)
    t1 = time.perf_counter()

    rows = (
        await session.execute(
            text(
                """
                select h.chunk_id, h.semantic_rank, h.keyword_rank, h.semantic_similarity,
                       h.keyword_score, h.rrf_score,
                       c.content, c.heading_path, c.has_code,
                       d.title, d.url, d.path,
                       s.slug, s.name, s.framework, s.version_label, s.license
                  from public.kb_hybrid_search(
                         cast(:vec as extensions.halfvec), :q, :n, :pool, :k, :sources
                       ) h
                  join public.kb_chunks c on c.id = h.chunk_id
                  join public.kb_documents d on d.id = c.document_id
                  join public.kb_sources s on s.id = c.source_id
                 order by h.rrf_score desc, h.chunk_id
                """
            ),
            {
                "vec": vector_literal(q_vec),
                "q": query,
                "n": CANDIDATES,
                "pool": CANDIDATE_POOL,
                "k": RRF_K,
                "sources": list(sources) if sources else None,
            },
        )
    ).all()
    t2 = time.perf_counter()

    if reranker is not None and rows:
        texts = [f"{r.heading_path}\n{r.content}"[:RERANK_CHARS] for r in rows]
        logits = await to_thread.run_sync(reranker.score, query, texts)
    else:  # degrade gracefully: rank by fused score, relevance from RRF position
        logits = [0.0 for _ in rows]
    t3 = time.perf_counter()

    scored = sorted(zip(rows, logits, strict=True), key=lambda x: (-x[1], -x[0].rrf_score, x[0].chunk_id))
    passages = [
        Passage(
            rank=i + 1,
            chunk_id=r.chunk_id,
            content=r.content,
            heading_path=r.heading_path,
            has_code=r.has_code,
            document_title=r.title,
            url=r.url,
            path=r.path,
            source_slug=r.slug,
            source_name=r.name,
            framework=r.framework,
            version=r.version_label,
            license=r.license,
            semantic_rank=r.semantic_rank,
            keyword_rank=r.keyword_rank,
            semantic_similarity=None
            if r.semantic_similarity is None
            else round(float(r.semantic_similarity), 4),
            keyword_score=None if r.keyword_score is None else round(float(r.keyword_score), 4),
            rrf_score=round(float(r.rrf_score), 6),
            rerank_logit=round(logit, 4),
            relevance=round(sigmoid(logit), 4) if reranker is not None else 0.0,
        )
        for i, (r, logit) in enumerate(scored[:top_k])
    ]
    return RetrievalResult(
        passages=passages,
        candidates_considered=len(rows),
        timings_ms={
            "embed": round((t1 - t0) * 1000),
            "search": round((t2 - t1) * 1000),
            "rerank": round((t3 - t2) * 1000),
        },
    )
