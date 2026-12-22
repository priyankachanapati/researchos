"""Retrieval evaluation, ablation and threshold calibration for the software KB.

Dataset: app/rag/eval/kb_eval.jsonl — one JSON object per line:
  {"id": "...", "question": "...", "answerable": true,
   "gold": [{"source": "scikit-learn", "path": "modules/cross_validation.rst"}]}
A retrieved passage is RELEVANT when its source slug and document path match a gold
entry (document-level relevance judgements, made by reading the documentation).
Unanswerable questions (answerable: false) are about topics the corpus does not cover;
they are used only to calibrate refusal.

Ablation (all four rankings come from the same candidate pool, so they are comparable):
  semantic  - cosine similarity only (HNSW)
  keyword   - Postgres full-text ts_rank_cd only
  hybrid    - Reciprocal Rank Fusion of both (k = 60)
  reranked  - hybrid top-30 reordered by the cross-encoder (the production ranking)

Metrics (per question, averaged): Hit@k for k in {1, 3, 5, 10} (= recall of "at least one
relevant passage in the top k"), MRR@10, nDCG@10 (binary gains; the ideal ranking places
every relevant passage found in the candidate pool first).

Calibration:
  τ_refuse  - top-passage relevance threshold maximising balanced accuracy (Youden's J)
              between answerable and unanswerable questions.
  τ_support - passage relevance threshold maximising passage-level balanced accuracy
              (Youden's J, relevant vs not) on the answerable questions' top-10 passages.
              (F1 was tried first and degenerated to ~0.01 because the F1 curve is flat
              under class imbalance; Youden's J is insensitive to the class ratio.)
"""

import json
import math
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from anyio import to_thread
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import Database, create_engine
from app.rag.confidence import CALIBRATION_FILE
from app.rag.models import default_embedder, default_reranker, sigmoid, vector_literal
from app.rag.retrieval import CANDIDATE_POOL, CANDIDATES, RERANK_CHARS, RRF_K

DATASET = Path(__file__).with_name("eval") / "kb_eval.jsonl"
KS = (1, 3, 5, 10, 30)  # hit@30 on the hybrid list = recall of the pool the reranker sees


@dataclass
class Candidate:
    chunk_id: int
    source: str
    path: str
    semantic_rank: int | None
    keyword_rank: int | None
    rrf_score: float
    relevance: float | None = None  # filled for the reranked top-30
    relevant: bool = False


def load_dataset(path: Path = DATASET) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    ids = [r["id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate ids in eval set")
    return rows


def _is_relevant(c: Candidate, gold: Sequence[dict[str, str]]) -> bool:
    return any(c.source == g["source"] and c.path == g["path"] for g in gold)


def hit_at(ranked: Sequence[Candidate], k: int) -> float:
    return 1.0 if any(c.relevant for c in ranked[:k]) else 0.0


def mrr_at(ranked: Sequence[Candidate], k: int = 10) -> float:
    for i, c in enumerate(ranked[:k], start=1):
        if c.relevant:
            return 1.0 / i
    return 0.0


def ndcg_at(ranked: Sequence[Candidate], n_relevant_in_pool: int, k: int = 10) -> float:
    dcg = sum(1.0 / math.log2(i + 1) for i, c in enumerate(ranked[:k], start=1) if c.relevant)
    ideal = sum(1.0 / math.log2(i + 1) for i in range(1, min(n_relevant_in_pool, k) + 1))
    return dcg / ideal if ideal else 0.0


def youden_threshold(pos: Sequence[float], neg: Sequence[float]) -> tuple[float, float, float, float]:
    """Threshold t on score where 'score >= t' predicts the positive class.
    Returns (t, J, true-positive rate, true-negative rate)."""
    best = (0.5, -1.0, 0.0, 0.0)
    for step in range(0, 101):
        t = step / 100
        tpr = sum(s >= t for s in pos) / len(pos) if pos else 0.0
        tnr = sum(s < t for s in neg) / len(neg) if neg else 0.0
        j = tpr + tnr - 1
        if j > best[1] + 1e-9:
            best = (t, j, tpr, tnr)
    return best


def f1_threshold(pos: Sequence[float], neg: Sequence[float]) -> tuple[float, float]:
    best = (0.5, -1.0)
    for step in range(1, 100):
        t = step / 100
        tp = sum(s >= t for s in pos)
        fp = sum(s >= t for s in neg)
        fn = len(pos) - tp
        f1 = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
        if f1 > best[1] + 1e-9:
            best = (t, f1)
    return best


async def _candidates(
    db: Database, query: str, embed: Callable[[str], list[float]]
) -> tuple[list[Candidate], dict[int, str]]:
    vec = await to_thread.run_sync(embed, query)
    async with db.system_transaction(actor_id="kb-eval") as s:
        rows = (
            await s.execute(
                text(
                    """select h.chunk_id, h.semantic_rank, h.keyword_rank, h.rrf_score,
                              src.slug, d.path, c.heading_path, c.content
                         from public.kb_hybrid_search(cast(:v as extensions.halfvec), :q, :n, :pool, :k, null) h
                         join public.kb_chunks c on c.id = h.chunk_id
                         join public.kb_documents d on d.id = c.document_id
                         join public.kb_sources src on src.id = c.source_id"""
                ),
                {
                    "v": vector_literal(vec),
                    "q": query,
                    "n": 2 * CANDIDATE_POOL,
                    "pool": CANDIDATE_POOL,
                    "k": RRF_K,
                },
            )
        ).all()
    cands = [
        Candidate(r.chunk_id, r.slug, r.path, r.semantic_rank, r.keyword_rank, float(r.rrf_score))
        for r in rows
    ]
    texts = {r.chunk_id: f"{r.heading_path}\n{r.content}"[:RERANK_CHARS] for r in rows}
    return cands, texts


async def evaluate(db: Database) -> dict[str, Any]:
    settings = get_settings()
    embedder = default_embedder(str(settings.model_cache_dir))
    reranker = default_reranker(str(settings.model_cache_dir), settings.kb_rerank_model)
    dataset = load_dataset()

    per_config: dict[str, dict[str, list[float]]] = {
        name: {m: [] for m in [*(f"hit@{k}" for k in KS), "mrr@10", "ndcg@10"]}
        for name in ("semantic", "keyword", "hybrid", "reranked")
    }
    top_answerable: list[float] = []
    top_unanswerable: list[float] = []
    rel_scores: list[float] = []
    nonrel_scores: list[float] = []
    failures: list[dict[str, Any]] = []

    for item in dataset:
        cands, texts = await _candidates(db, item["question"], embedder.embed_query)
        gold = item.get("gold", [])
        for c in cands:
            c.relevant = _is_relevant(c, gold)
        hybrid = sorted(cands, key=lambda c: (-c.rrf_score, c.chunk_id))
        rerank_pool = hybrid[:CANDIDATES]
        logits = await to_thread.run_sync(
            reranker.score, item["question"], [texts[c.chunk_id] for c in rerank_pool]
        )
        for c, lg in zip(rerank_pool, logits, strict=True):
            c.relevance = sigmoid(lg)
        reranked = sorted(rerank_pool, key=lambda c: (-(c.relevance or 0.0), c.chunk_id))
        top = reranked[0].relevance if reranked else 0.0

        if not item["answerable"]:
            top_unanswerable.append(top or 0.0)
            continue
        top_answerable.append(top or 0.0)
        rankings = {
            "semantic": sorted([c for c in cands if c.semantic_rank], key=lambda c: c.semantic_rank or 0),
            "keyword": sorted([c for c in cands if c.keyword_rank], key=lambda c: c.keyword_rank or 0),
            "hybrid": hybrid,
            "reranked": reranked,
        }
        n_rel = sum(c.relevant for c in cands)
        for name, ranked in rankings.items():
            m = per_config[name]
            for k in KS:
                m[f"hit@{k}"].append(hit_at(ranked, k))
            m["mrr@10"].append(mrr_at(ranked))
            m["ndcg@10"].append(ndcg_at(ranked, n_rel))
        for c in reranked[:10]:
            (rel_scores if c.relevant else nonrel_scores).append(c.relevance or 0.0)
        if not hit_at(reranked, 5):
            failures.append(
                {
                    "id": item["id"],
                    "question": item["question"],
                    "gold": gold,
                    "top3": [f"{c.source}:{c.path}" for c in reranked[:3]],
                    "in_pool": n_rel,
                }
            )

    refuse_t, j, answer_rate, refusal_rate = youden_threshold(top_answerable, top_unanswerable)
    support_t, support_j, rel_tpr, rel_tnr = youden_threshold(rel_scores, nonrel_scores)
    _, support_f1 = f1_threshold(rel_scores, nonrel_scores)
    summary = {
        name: {m: round(statistics.fmean(v), 4) if v else 0.0 for m, v in metrics.items()}
        for name, metrics in per_config.items()
    }
    return {
        "evaluated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "questions": {"answerable": len(top_answerable), "unanswerable": len(top_unanswerable)},
        "retrieval": summary,
        "calibration": {
            "refuse_below": refuse_t,
            "youden_j": round(j, 4),
            "answerable_kept": round(answer_rate, 4),
            "unanswerable_refused": round(refusal_rate, 4),
            "support": support_t,
            "support_youden_j": round(support_j, 4),
            "support_relevant_recall": round(rel_tpr, 4),
            "support_irrelevant_rejected": round(rel_tnr, 4),
            "support_passage_f1_best": round(support_f1, 4),
        },
        "top_relevance": {
            "answerable_median": round(statistics.median(top_answerable), 4) if top_answerable else None,
            "unanswerable_median": round(statistics.median(top_unanswerable), 4)
            if top_unanswerable
            else None,
        },
        "failures_hit@5": failures,
    }


def render_report(result: dict[str, Any]) -> str:
    r = result["retrieval"]
    lines = [
        "| Ranking | Hit@1 | Hit@3 | Hit@5 | Hit@10 | Hit@30 | MRR@10 | nDCG@10 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name in ("semantic", "keyword", "hybrid", "reranked"):
        m = r[name]
        lines.append(
            f"| {name} | {m['hit@1']:.3f} | {m['hit@3']:.3f} | {m['hit@5']:.3f} | {m['hit@10']:.3f} | {m['hit@30']:.3f} "
            f"| {m['mrr@10']:.3f} | {m['ndcg@10']:.3f} |"
        )
    c = result["calibration"]
    q = result["questions"]
    lines += [
        "",
        f"Questions: {q['answerable']} answerable, {q['unanswerable']} unanswerable "
        f"(evaluated {result['evaluated_at']}).",
        "",
        f"- τ_refuse = **{c['refuse_below']:.2f}** (Youden J = {c['youden_j']:.3f}): keeps "
        f"{c['answerable_kept']:.0%} of answerable questions, refuses {c['unanswerable_refused']:.0%} of "
        "unanswerable ones.",
        f"- τ_support = **{c['support']:.2f}** (Youden J = {c['support_youden_j']:.3f}: keeps "
        f"{c['support_relevant_recall']:.0%} of relevant passages, rejects {c['support_irrelevant_rejected']:.0%} of irrelevant ones).",
        f"- Median top relevance: answerable {result['top_relevance']['answerable_median']}, "
        f"unanswerable {result['top_relevance']['unanswerable_median']}.",
    ]
    if result["failures_hit@5"]:
        lines += ["", "Answerable questions with no relevant passage in the reranked top 5:", ""]
        for f in result["failures_hit@5"]:
            lines.append(
                f"- `{f['id']}` {f['question']} (top: {', '.join(f['top3'])}; relevant in pool: {f['in_pool']})"
            )
    return "\n".join(lines) + "\n"


async def run_cli(*, write_calibration: bool, report: Path | None) -> int:
    settings = get_settings()
    db = Database(create_engine(settings.database_url.get_secret_value()))
    try:
        result = await evaluate(db)
    finally:
        await db.dispose()
    print(json.dumps({k: v for k, v in result.items() if k != "failures_hit@5"}, indent=2))
    print(render_report(result))
    if write_calibration:
        c = result["calibration"]
        CALIBRATION_FILE.write_text(
            json.dumps(
                {
                    "refuse_below": c["refuse_below"],
                    "support": c["support"],
                    "high": 0.75,
                    "medium": 0.50,
                    "note": f"calibrated on {sum(result['questions'].values())} labelled questions "
                    f"({result['evaluated_at']}); refusal Youden J={c['youden_j']}, support Youden J={c['support_youden_j']}",
                },
                indent=2,
            )
            + "\n"
        )
        print(f"wrote {CALIBRATION_FILE}")
    if report:
        report.write_text(json.dumps(result, indent=2) + "\n")
    return 0
