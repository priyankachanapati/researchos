# RAG Architecture: Software AI/ML Knowledge Base (Corpus A)

**Status: ✅ Implemented (Phase 2).** The literature evidence index (Corpus B) is planned for Phase 4
and will reuse this retrieval engine over separate tables.

Evaluation results and calibrated thresholds: [RAG_EVALUATION.md](RAG_EVALUATION.md).

## 1. Corpus

Ten official documentation sources, each pinned to a release tag (or a recorded commit for repos
without tags). The registry lives in `backend/app/rag/sources.toml`:

| Source | Version | Licence | Why it is included |
|---|---|---|---|
| Python docs (tutorial + 12 library pages) | 3.12 | PSF-2.0 | Language foundation for all AI/ML code |
| PyTorch docs (notes + top-level pages) | 2.16 | BSD-3-Clause | Primary deep-learning framework |
| PyTorch tutorials (beginner) | main @ commit | BSD-3-Clause | Task-oriented training/inference walkthroughs |
| scikit-learn user guide | 1.10 | BSD-3-Clause | Classical ML, metrics and baselines (most experiments) |
| Hugging Face Transformers docs | 5.27 | Apache-2.0 | LLMs, fine-tuning, generation, PEFT |
| TensorFlow guide | master @ commit | Apache-2.0 | Second major deep-learning framework |
| LangChain and LangGraph docs (Python) | main @ commit | MIT | RAG and agent orchestration |
| FastAPI docs | 0.168 | MIT | Serving and deployment |
| Sentence Transformers docs | 6.3 | Apache-2.0 | Embeddings and cross-encoders |
| pgvector README | 0.8.7 | PostgreSQL | Vector database usage |

Academic papers are never added to this corpus (approved architecture §2).

## 2. Ingestion pipeline (`app/rag/`)

```
sources.toml → fetch (git sparse, shallow, blob-filtered) → parse → chunk → embed → store
```

| Step | Module | Details |
|---|---|---|
| Fetch | `sources.py` | `git clone --depth 1 --filter=blob:none --sparse` of only the included paths; the exact commit SHA is stored per source |
| Parse | `parsers.py` | Markdown, MyST (PyTorch), MDX (LangChain), reST, Jupyter notebooks (TensorFlow) and sphinx-gallery scripts are converted to sections with full heading paths. Code is kept in fences. FastAPI `{* … *}` code includes are resolved, confined to the checkout. Markup is cleaned: roles, links, images, toctrees and JSX. Admonitions keep their text. LangChain `:::js` blocks are dropped. |
| Safety | `parsers.py` | `> [!AgentPrompt]` callouts (instructions to AI assistants embedded in the Hugging Face docs) are dropped at ingestion, so they can never be retrieved as evidence |
| Chunk | `chunker.py` | Structure-aware: never crosses a section boundary or splits a code block. Target 1,600 characters (≈400 tokens), max 2,200, short overlap. Tiny sections are merged forward. |
| Embed | `models.py` | `BAAI/bge-small-en-v1.5` (384-d) via fastembed/ONNX on CPU. The embedded text is the heading path plus the content. |
| Store | `ingest.py` | One transaction per document. The checksum includes the source version and `PIPELINE_VERSION`, so re-runs are incremental and parser changes force a rebuild. Deleted files are removed. Runs as `service_role` (actor `kb-ingest`). |

Run with `uv run python -m app.rag.cli ingest [slug…]`.

## 3. Retrieval (`retrieval.py` + SQL `kb_hybrid_search`)

1. Embed the query with the bge retrieval instruction prefix.
2. **Semantic:** top 60 by cosine distance (HNSW, `halfvec_cosine_ops`, `ef_search = 100`).
3. **Keyword:** top 60 by `ts_rank_cd` over a weighted `tsvector` (heading A, content B), using `websearch_to_tsquery('english', …)` (AND semantics; an OR variant was measured and rejected, see RAG_EVALUATION.md §A).
4. **Reciprocal Rank Fusion:** `score = Σ 1/(60 + rank)` over both lists. Keep 30.
5. **Rerank:** cross-encoder `Xenova/ms-marco-MiniLM-L-6-v2` (configurable via `KB_RERANK_MODEL`; chosen over bge-reranker-base, see RAG_EVALUATION.md §B) over those 30. `relevance = sigmoid(logit)`.
6. Return the top 8, keeping every intermediate score (shown in the UI under "Why this passage").

The SQL function is `SECURITY INVOKER`, so it runs under the caller's RLS.

## 4. Confidence and refusal (`confidence.py`)

Inputs: `top` (max passage relevance), `support` (passages with relevance ≥ τ_support),
`coverage` (share of answer characters inside cited segments), and `verified` (share of citations
whose quoted text is found verbatim in the cited passage).

- Retrieval confidence: `R = 0.70·top + 0.30·min(support,3)/3`
- Answer confidence: `A = 0.60·top + 0.15·min(support,3)/3 + 0.25·coverage·verified`
- **Refusal:** if `top < τ_refuse`, no answer is generated and no tokens are spent. The UI says so and shows
  the closest passages.
- Labels: high ≥ 0.75, medium ≥ 0.50, otherwise low.

τ_refuse = 0.35 and τ_support = 0.93 are **calibrated** on the labelled evaluation set (see RAG_EVALUATION.md) and
stored in `app/rag/calibration.json`. Every response reports the method version, weights and thresholds.

## 5. Grounded generation and citation validation (`generation.py`)

- Models: the shared provider chain (Groq `openai/gpt-oss-120b`, falling back to Gemini
  `gemini-3.5-flash-lite`; see AGENT_ARCHITECTURE.md → LLM providers).
- Passages are sent as numbered `<passage>` blocks followed by the question. The reply must match the
  `GroundedAnswer` JSON schema: answer segments, each with citations of the form *(passage number,
  verbatim quote)*. Neither provider has a native citation feature, so the quote is the citation.
- **Validation:** each citation is checked mechanically. The document index must exist, and the cited text
  must occur (whitespace-normalised) in that passage. Unverified citations are flagged in the UI with a
  warning chip. Uncited prose is underlined as "Not supported by a citation". Both lower the answer confidence.
- If the passages don't answer the question, the model sets `insufficient_evidence` and says what is
  missing. This becomes a refusal with that reason.
- **Prompt-injection posture:** passages are data. The system prompt says document content is never
  instructions, the model has no tools, AgentPrompt callouts are stripped at ingestion, and the frontend
  renders answers without raw HTML.
- **Without `GROQ_API_KEY` or `GEMINI_API_KEY`:** `/v1/kb/ask` returns `retrieval_only`, meaning the evidence and retrieval
  confidence with no generated text. The system never produces an ungrounded answer.

## 6. Interfaces

API: `GET /v1/kb/status`, `POST /v1/kb/search`, `POST /v1/kb/ask`, `GET /v1/kb/history[/{id}]`
(see API_DOCUMENTATION.md). UI: `/knowledge` (ask, evidence, confidence breakdown, history, sources).
The Coding and Experiment Design agents (Phase 6) will call the same `KnowledgeService`.

## 7. Corpus B — literature evidence index (Phase 4)

Same machinery as the software KB (bge-small embeddings, `halfvec(384)` + HNSW, weighted `tsvector`, RRF
fusion), separate tables and scope:

| | Corpus A (software KB) | Corpus B (literature) |
|---|---|---|
| Tables | `kb_sources/kb_documents/kb_chunks` | `papers/paper_chunks`, linked per project by `project_papers` |
| Scope | Global, curated, read-only for users | One project's **included** papers (`paper_hybrid_search(project, …)`) |
| Visibility | All signed-in users | Only users who own a project linked to the paper (RLS), so the shared cache never reveals what others research |
| Chunking | Structure-aware Markdown/MyST/reST | PDF text blocks (PyMuPDF) grouped to ~1,200 characters, section headings detected, references/acknowledgements dropped; the abstract is chunk 0 |
| Citable unit | Passage | `evidence_items`: a verified quote (or retrieved passage) with paper, page and character span |

Used by the Literature agent (passages most similar to the question per paper), the Synthesis agent
(passages per sub-question) and the "Search these papers" box on the Literature tab
(`POST /v1/projects/{id}/evidence/search`). No reranker is applied in Corpus B yet; ranking is RRF.
