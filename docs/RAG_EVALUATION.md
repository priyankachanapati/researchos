# RAG Evaluation: Software AI/ML Knowledge Base

Evaluated 2026-12-22 on the full corpus: 10 sources, 630 documents, 7,756 passages. All runs are
deterministic: local models, a fixed corpus, and the same labels for every compared configuration.
Re-run with `uv run python -m app.rag.cli eval [--write-calibration]`.

## Dataset (`backend/app/rag/eval/kb_eval.jsonl`)
- **62 answerable** technical questions, written the way a researcher asks them. They cover all
  10 sources (Python 9, PyTorch 13, scikit-learn 12, Hugging Face 8, TensorFlow 4,
  LangChain/LangGraph 6, FastAPI 6, Sentence Transformers 2, pgvector 2).
- Each has **document-level gold labels**: the official page(s) that answer it, chosen by reading the
  documentation.
- **15 unanswerable** questions on topics outside the corpus (Kubernetes TLS, CSS, tax filing, Julia's
  Flux.jl, …). These are used only to calibrate refusal.
- **One label adjudication**, recorded in the file. For `pt-mps` (running PyTorch on Apple silicon),
  `transformers:apple_silicon.md` was added after reading it, because it explains the MPS backend
  directly. It was added *before* the compared runs below, and all of them use the same labels.
  Three other misses (`sk-pca`, `pt-ddp`, `pt-transfer`) were inspected. The retrieved pages did
  not answer the question, so those misses stand.

Metrics: Hit@k = share of questions with ≥1 relevant passage in the top k. MRR@10 and nDCG@10 use
binary gains, with the ideal ranking built from the relevant passages found in the candidate pool.

## Final configuration (production)
Semantic (bge-small) + keyword (`websearch_to_tsquery`, AND) → RRF (k=60) → top 30 → cross-encoder
`ms-marco-MiniLM-L-6-v2`.

| Ranking | Hit@1 | Hit@3 | Hit@5 | Hit@10 | Hit@30 | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|---|---|
| semantic only | 0.742 | 0.919 | 0.935 | 0.968 | 0.984 | 0.835 | 0.652 |
| keyword only | 0.387 | 0.468 | 0.484 | 0.484 | 0.484 | 0.426 | 0.184 |
| hybrid (RRF) | 0.710 | 0.952 | 0.952 | 0.968 | 0.984 | 0.825 | 0.636 |
| **reranked (production)** | 0.710 | 0.903 | **0.919** | 0.952 | 0.984 | 0.802 | 0.636 |

### Calibration (written to `app/rag/calibration.json`)
| Threshold | Value | Method | Result |
|---|---|---|---|
| τ_refuse (top relevance) | **0.35** | Youden's J, answerable vs unanswerable | J = 0.901: answers **97%** of answerable questions (60/62) and refuses **93%** of unanswerable ones (14/15) |
| τ_support (passage relevance) | **0.93** | Youden's J, relevant vs non-relevant passages | J = 0.221: weakly discriminative (see limitations) |

Median top relevance is **0.9986** for answerable questions and **0.0005** for unanswerable ones,
so the refusal decision has a wide margin.

## Ablations

### A. Keyword semantics: AND vs OR (negative result, not adopted)
The `websearch_to_tsquery` AND semantics looked like a weakness: keyword-only Hit@10 was 0.484. An
OR variant (`plainto_tsquery` with `&` replaced by `|`) was implemented and measured on the same labels:

| | keyword Hit@10 | hybrid Hit@5 | reranker pool Hit@30 | reranked Hit@5 |
|---|---|---|---|---|
| AND (kept) | 0.484 | **0.952** | **0.984** | 0.919 |
| OR | **0.710** | 0.823 | 0.968 | 0.919 |

OR improves keyword retrieval *in isolation*, but it floods the fusion with weakly matching chunks.
That lowers the recall of the pool the reranker sees and hurts the RRF fallback ranking. The
production ranking is unchanged. **AND was kept and the OR migration was withdrawn.** It had only
been applied to the local development database.

### B. Reranker: MiniLM-L-6 vs bge-reranker-base (MiniLM kept)
| Reranker | Hit@1 | Hit@5 | MRR@10 | Refusal (kept / refused) | Support J | Eval wall time (77 q, CPU) |
|---|---|---|---|---|---|---|
| **ms-marco-MiniLM-L-6-v2** | 0.710 | 0.919 | 0.802 | 97% / 93% | 0.221 | ~2 min |
| bge-reranker-base | 0.742 | 0.919 | 0.820 | 90% / 100% | 0.301 | ~17.5 min (incl. first-time download) |

bge-reranker-base ranks slightly better at the very top but gives the same Hit@5 and a less balanced
refusal, at roughly an order of magnitude more CPU per question. Given the project's energy-aware
objective, **MiniLM is the production choice**. The model is configurable (`KB_RERANK_MODEL`) and the
comparison can be re-run.

## Observations and limitations
1. **The reranker does not beat semantic-only retrieval on this set** (Hit@5 0.919 vs 0.935). Its value
   here is the **calibrated relevance score**: it separates answerable from unanswerable questions almost
   perfectly (J = 0.90), which powers refusal. Whether cosine similarity alone could serve as the
   refusal signal has not been measured yet; that is future work.
2. **τ_support is only weakly discriminative** (J ≈ 0.22). Two causes are likely: the labels are
   document-level and incomplete (many non-gold passages are genuinely relevant), and MiniLM scores
   saturate near 1. The support term therefore carries a small weight in the confidence formula
   (0.30 retrieval, 0.15 answer).
3. **Remaining misses** (5/62 not in the reranked top 5):
   - `py-cache`: "memoize" vs the docs' "cache". The relevant passage is not in the pool, a vocabulary mismatch.
   - `py-counter`: `collections.Counter` is outranked by `itertools`.
   - `pt-ddp`, `pt-transfer`: framework confusion, where Hugging Face pages outrank the PyTorch ones.
   - `sk-pca`: an overview page outranks `decomposition.rst`.

   Candidate improvements: query expansion or synonyms, and a source-aware boost when the question
   names a framework.
4. **Generated answers** (citation coverage and verification) are not evaluated yet: this needs a Groq or
   Gemini API key. The retrieval and refusal numbers above do not depend on the generator.
5. The set has 77 questions, so differences of 1–2 questions (≈0.016–0.032 Hit) are within noise.
