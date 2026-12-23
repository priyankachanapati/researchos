"""The offline KB retrieval dataset export (real Postgres)."""

import io
import json
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import text

from app.db.session import Database
from app.experiments.datasets import CATALOGUE, export_kb_retrieval, files_for

from .orchestration.conftest import HashEmbedder

pytestmark = pytest.mark.db


async def test_kb_export_shapes_alignment_and_cache(database: Database, tmp_path: Path) -> None:
    vec = "[" + ",".join(["0.1"] * 384) + "]"
    async with database.system_transaction() as s:
        await s.execute(
            text(
                "insert into public.kb_sources (slug, name, framework, repo_url, ref, version_label, license, homepage_url) "
                "values ('t-src', 'T', 'T', 'https://x', 'main', '1', 'MIT', 'https://x') on conflict (slug) do nothing"
            )
        )
        doc = (
            await s.execute(
                text(
                    "insert into public.kb_documents (source_id, path, url, title, checksum) "
                    "select id, 'docs/a.md', 'https://x/a', 'A', 'c' from public.kb_sources where slug = 't-src' "
                    "on conflict (source_id, path) do update set title = excluded.title returning id"
                )
            )
        ).scalar_one()
        for i in range(3):
            await s.execute(
                text(
                    "insert into public.kb_chunks (document_id, source_id, chunk_index, heading_path, content, token_estimate, "
                    "embedding) select :d, source_id, :i, 'H', :c, 5, cast(:v as extensions.halfvec) "
                    "from public.kb_documents where id = :d on conflict (document_id, chunk_index) do nothing"
                ),
                {"d": doc, "i": i, "c": f"chunk {i}", "v": vec},
            )
    files = await export_kb_retrieval(database, HashEmbedder(), tmp_path)
    assert set(files) == set(CATALOGUE["researchos-kb-retrieval"].files)
    rows = [json.loads(x) for x in files["kb_chunks.jsonl"].decode().splitlines()]
    chunks = np.load(io.BytesIO(files["kb_chunk_embeddings.npy"]), allow_pickle=False)
    questions = np.load(io.BytesIO(files["kb_eval_embeddings.npy"]), allow_pickle=False)
    assert chunks.shape == (len(rows), 384) and chunks.dtype == np.float16
    assert questions.shape == (77, 384)
    assert {"chunk_id", "source", "path", "heading", "text"} <= set(rows[0])
    assert any(r["source"] == "t-src" and r["path"] == "docs/a.md" for r in rows)
    cached = list(tmp_path.iterdir())  # noqa: ASYNC240 - test assertion
    assert len(cached) == 1  # second call is served from the cache
    assert await export_kb_retrieval(database, HashEmbedder(), tmp_path) == files
    assert await files_for(["sklearn-bundled"], database, HashEmbedder(), tmp_path) == {}
