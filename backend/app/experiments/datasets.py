"""Datasets available inside the (offline) sandbox.

The sandbox has no network, so experiments may only use data the platform provides:

* `researchos-kb-retrieval` — the software-documentation knowledge base (Corpus A) as a
  retrieval benchmark: every chunk with its source and document path, the chunk embeddings
  already stored in Postgres (bge-small-en-v1.5, 384-d, float16), and the 77 labelled
  evaluation questions with gold (source, path) documents and their query embeddings.
  Enables dense vs sparse vs fused retrieval experiments without any model download.
* `sklearn-bundled` — scikit-learn's bundled toy datasets (iris, digits, wine,
  breast_cancer, diabetes), loaded with sklearn.datasets.load_* and shipped with the library.

Exports are cached on disk, keyed by the corpus state and the evaluation file checksum.
"""

import asyncio
import hashlib
import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import text

from app.db.session import Database
from app.rag.models import Embedder

EVAL_FILE = Path(__file__).resolve().parents[1] / "rag" / "eval" / "kb_eval.jsonl"


@dataclass(frozen=True)
class DatasetInfo:
    id: str
    title: str
    description: str
    license: str
    files: tuple[str, ...]
    schema: str


CATALOGUE: dict[str, DatasetInfo] = {
    "researchos-kb-retrieval": DatasetInfo(
        id="researchos-kb-retrieval",
        title="ResearchOS AI/ML documentation retrieval benchmark",
        description="7.7k chunks of official AI/ML software documentation (Python, PyTorch, TensorFlow, "
        "scikit-learn, Hugging Face, LangChain/LangGraph, FastAPI, sentence-transformers, pgvector) with "
        "precomputed dense embeddings, and 77 labelled questions (62 answerable with gold documents, 15 "
        "off-topic) with query embeddings.",
        license="Each chunk keeps its source's licence "
        "(PSF-2.0, BSD-3-Clause, Apache-2.0, MIT; see `source`).",
        files=("kb_chunks.jsonl", "kb_chunk_embeddings.npy", "kb_eval.jsonl", "kb_eval_embeddings.npy"),
        schema="data/kb_chunks.jsonl: one JSON object per line {chunk_id:int, source:str, path:str, "
        "heading:str, text:str}; row i matches row i of data/kb_chunk_embeddings.npy (float16, shape "
        "[n_chunks, 384], L2-normalised: cosine = dot product). data/kb_eval.jsonl: {id, question, "
        "answerable:bool, gold:[{source, path}]}; row i matches data/kb_eval_embeddings.npy (float16, "
        "[77, 384]). A retrieved chunk is relevant when its (source, path) is in the question's gold list.",
    ),
    "sklearn-bundled": DatasetInfo(
        id="sklearn-bundled",
        title="scikit-learn bundled toy datasets",
        description="iris, digits, wine, breast_cancer, diabetes via sklearn.datasets.load_*() "
        "(no download).",
        license="BSD-3-Clause (scikit-learn)",
        files=(),
        schema="Use sklearn.datasets.load_iris() etc. Do not use fetch_*() functions: they need the network.",
    ),
}


def catalogue_text() -> str:
    return "\n".join(f"- {d.id}: {d.title}. {d.description} Licence: {d.license}" for d in CATALOGUE.values())


def schema_text(dataset_ids: list[str]) -> str:
    return "\n".join(f"- {CATALOGUE[i].id}: {CATALOGUE[i].schema}" for i in dataset_ids if i in CATALOGUE)


def _parse_vec(value: str) -> list[float]:
    return [float(x) for x in value.strip("[]").split(",")]


async def export_kb_retrieval(db: Database, embedder: Embedder, cache_dir: Path) -> dict[str, bytes]:
    import numpy as np

    eval_bytes = EVAL_FILE.read_bytes()
    async with db.system_transaction() as s:
        state = (await s.execute(text("select count(*), coalesce(max(id), 0) from public.kb_chunks"))).one()
    key = hashlib.sha256(f"{state[0]}:{state[1]}:".encode() + eval_bytes).hexdigest()[:16]
    cache = cache_dir / f"kb-retrieval-{key}"
    names = CATALOGUE["researchos-kb-retrieval"].files
    if all((cache / n).exists() for n in names):
        return {n: (cache / n).read_bytes() for n in names}

    async with db.system_transaction() as s:
        rows = (
            await s.execute(
                text(
                    "select c.id, s.slug, d.path, c.heading_path, c.content, c.embedding::text "
                    "from public.kb_chunks c join public.kb_documents d on d.id = c.document_id "
                    "join public.kb_sources s on s.id = c.source_id order by c.id"
                )
            )
        ).all()
    lines = [
        json.dumps({"chunk_id": r[0], "source": r[1], "path": r[2], "heading": r[3], "text": r[4]})
        for r in rows
    ]
    chunk_vecs = np.asarray([_parse_vec(r[5]) for r in rows], dtype=np.float16)
    questions = [json.loads(line) for line in eval_bytes.decode().splitlines() if line.strip()]
    q_vecs = await asyncio.to_thread(lambda: [embedder.embed_query(q["question"]) for q in questions])
    q_arr = np.asarray(q_vecs, dtype=np.float16)

    def npy(arr: Any) -> bytes:
        buf = io.BytesIO()
        np.save(buf, arr, allow_pickle=False)
        return buf.getvalue()

    out = {
        "kb_chunks.jsonl": ("\n".join(lines) + "\n").encode(),
        "kb_chunk_embeddings.npy": npy(chunk_vecs),
        "kb_eval.jsonl": eval_bytes,
        "kb_eval_embeddings.npy": npy(q_arr),
    }
    cache.mkdir(parents=True, exist_ok=True)
    for name, blob in out.items():
        (cache / name).write_bytes(blob)
    return out


async def files_for(
    dataset_ids: list[str], db: Database, embedder: Embedder, cache_dir: Path
) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    if "researchos-kb-retrieval" in dataset_ids:
        files.update(await export_kb_retrieval(db, embedder, cache_dir))
    return files
