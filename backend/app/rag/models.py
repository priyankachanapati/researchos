"""Local embedding and reranking models (fastembed / ONNX Runtime, CPU).

- Embeddings: BAAI/bge-small-en-v1.5, 384 dimensions, cosine similarity. Queries get the
  model card's retrieval instruction prefix; passages are embedded as-is.
- Reranker: cross-encoder Xenova/ms-marco-MiniLM-L-6-v2. Its raw logit is mapped to a
  relevance probability with the logistic function (see confidence.py).

Both run locally: free, deterministic (same input → same vector) and measurable for the
energy accounting in Phase 9. Models download once into MODEL_CACHE_DIR.
"""

import math
import threading
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Protocol

EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
EMBEDDING_DIM = 384
RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class Reranker(Protocol):
    def score(self, query: str, passages: Sequence[str]) -> list[float]: ...


def sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x)) if x >= 0 else math.exp(x) / (1.0 + math.exp(x))


class FastEmbedEmbedder:
    def __init__(self, cache_dir: Path, batch_size: int = 64) -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding(EMBEDDING_MODEL, cache_dir=str(cache_dir))
        self._batch = batch_size
        self._lock = threading.Lock()  # ONNX session reused across threads

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        with self._lock:
            return [vec.tolist() for vec in self._model.embed(list(texts), batch_size=self._batch)]

    def embed_query(self, text: str) -> list[float]:
        with self._lock:
            vec = next(iter(self._model.embed([QUERY_PREFIX + text])))
        return [float(x) for x in vec.tolist()]


class FastEmbedReranker:
    def __init__(self, cache_dir: Path, model_name: str = RERANK_MODEL) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.model_name = model_name
        self._model = TextCrossEncoder(model_name, cache_dir=str(cache_dir))
        self._lock = threading.Lock()

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        if not passages:
            return []
        with self._lock:
            return [float(s) for s in self._model.rerank(query, list(passages))]


@lru_cache(maxsize=1)
def default_embedder(cache_dir: str) -> FastEmbedEmbedder:
    return FastEmbedEmbedder(Path(cache_dir))


@lru_cache(maxsize=2)
def default_reranker(cache_dir: str, model_name: str = RERANK_MODEL) -> FastEmbedReranker:
    return FastEmbedReranker(Path(cache_dir), model_name)


def vector_literal(vec: Sequence[float]) -> str:
    """pgvector text format: '[0.1,0.2,...]' (cast to halfvec in SQL)."""
    if len(vec) != EMBEDDING_DIM:
        raise ValueError(f"expected {EMBEDDING_DIM}-d vector, got {len(vec)}")
    return "[" + ",".join(f"{x:.6g}" for x in vec) + "]"
