# RAG Architecture

**Status: ⏳ Planned (Phase 2 software KB; Phase 4 literature evidence index). Not implemented yet.**

Approved design: [ARCHITECTURE_PROPOSAL.md §2 and §8](ARCHITECTURE_PROPOSAL.md).

Summary of the decisions:
- **One retrieval engine, two separate corpora.** (A) the Software AI/ML documentation knowledge base
  (primary RAG), and (B) the per-project literature evidence index. They are never mixed.
- Sources ingested from official documentation repositories at pinned versions, with licence recorded.
- Structure-aware chunking (≈400–600 tokens, heading path prefix, code blocks kept intact).
- Local embeddings `BAAI/bge-small-en-v1.5` (384-d) via fastembed, stored as pgvector `halfvec`.
- Hybrid retrieval: HNSW cosine + Postgres full-text, fused with Reciprocal Rank Fusion, then reranked by
  a cross-encoder.
- Confidence is computed from documented components and calibrated on a labelled AI/ML Q&A set. Below
  the threshold the system refuses instead of answering.
- Every `[n]` citation is validated against the retrieved passages.

This document will hold the implemented pipeline, SQL functions, calibration results and evaluation
metrics once Phase 2 is built.
