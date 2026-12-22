"""Knowledge-base API against the real schema, with deterministic fake models.

A tiny two-source corpus is ingested through the real pipeline (parse → chunk → embed →
store) using a hashing bag-of-words embedder, so the SQL hybrid search, RRF fusion,
reranking, refusal gate, storage and RLS are all exercised for real.
"""

import hashlib
import math
import re
import uuid
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import httpx
import psycopg
import pytest

from app.core.auth import ClerkJWTVerifier
from app.db.session import Database
from app.main import create_app
from app.rag.confidence import Thresholds
from app.rag.generation import Citation, GenerationResult, Segment
from app.rag.ingest import ingest_source
from app.rag.retrieval import Passage
from app.rag.service import KnowledgeService
from app.rag.sources import FetchedSource, SourceConfig

from ..conftest import TokenFactory, _settings, new_user_id

pytestmark = pytest.mark.db

WORD = re.compile(r"[a-z0-9_]+")


class HashEmbedder:
    def _vec(self, text: str) -> list[float]:
        v = [0.0] * 384
        for w in WORD.findall(text.lower()):
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 384] += 1.0  # noqa: S324 - not security
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


class OverlapReranker:
    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        q = set(WORD.findall(query.lower())) - {"how", "do", "i", "a", "the", "with", "in", "to"}
        return [2.0 * len(q & set(WORD.findall(p.lower()))) - 3.0 for p in passages]


class ScriptedGenerator:
    def __init__(self) -> None:
        self.calls = 0

    async def generate(self, query: str, passages: list[Passage]) -> GenerationResult:
        self.calls += 1
        quote = passages[0].content[:30]
        return GenerationResult(
            status="answered",
            segments=[Segment("Grounded answer.", [Citation(1, quote, 0, 30, True)])],
            model="test-model",
            usage={"input_tokens": 10, "output_tokens": 5},
            latency_ms=1,
        )


def _write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def _source(slug: str, root: Path) -> FetchedSource:
    cfg = SourceConfig(
        slug=slug, name=f"{slug} docs", framework=slug.title(), repo=f"https://example.test/{slug}",
        ref="v1", version_label="1.0", license="MIT", homepage=f"https://{slug}.test/", root="docs",
        include=("*.md",), exclude=(), url_base=f"https://{slug}.test/", url_ext="/",
    )  # fmt: skip
    return FetchedSource(config=cfg, checkout=root, commit_sha="abc123")


@pytest.fixture(scope="module")
async def corpus(database: Database, tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[str]:
    suffix = uuid.uuid4().hex[:6]
    torch_root = tmp_path_factory.mktemp("torchdocs")
    _write(torch_root, "docs/optim.md", "# Optimizers\n\n## Learning rate schedulers\n\n"
           "Use torch.optim.lr_scheduler.StepLR to decay the learning rate every step_size epochs "
           "of training. Call scheduler.step() after optimizer.step().\n")  # fmt: skip
    _write(torch_root, "docs/data.md", "# Data loading\n\n## DataLoader\n\n"
           "The DataLoader combines a dataset and a sampler and provides batching and shuffling "
           "of samples over the dataset for training loops.\n")  # fmt: skip
    sk_root = tmp_path_factory.mktemp("skdocs")
    _write(sk_root, "docs/cv.md", "# Cross-validation\n\n## Computing scores\n\n"
           "Use cross_val_score with an estimator and cv=5 to evaluate a model by k-fold "
           "cross-validation and report the mean accuracy of the folds.\n")  # fmt: skip
    embedder = HashEmbedder()
    s1 = await ingest_source(database, _source(f"torch{suffix}", torch_root), embedder)
    s2 = await ingest_source(database, _source(f"sk{suffix}", sk_root), embedder)
    assert s1.documents_written == 2 and s2.documents_written == 1
    yield suffix


@pytest.fixture
async def kb_client(
    verifier: ClerkJWTVerifier, database: Database, corpus: str
) -> AsyncIterator[tuple[httpx.AsyncClient, ScriptedGenerator, str]]:
    gen = ScriptedGenerator()
    svc = KnowledgeService(
        embedder=HashEmbedder(),
        reranker=OverlapReranker(),
        generator=gen,
        thresholds=Thresholds(refuse_below=0.5, support=0.5),
    )
    app = create_app(_settings(), verifier=verifier, database=database, knowledge=svc)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c, gen, corpus


def auth(make_token: TokenFactory, uid: str | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(uid or new_user_id())}"}


async def test_ingestion_is_incremental(database: Database, corpus: str, tmp_path: Path) -> None:
    root = tmp_path
    _write(root, "docs/a.md", "# A\n\n" + "Stable content about tensors and gradients. " * 10)
    src = _source(f"inc{uuid.uuid4().hex[:6]}", root)
    first = await ingest_source(database, src, HashEmbedder())
    again = await ingest_source(database, src, HashEmbedder())
    assert first.documents_written == 1 and again.documents_unchanged == 1 and again.chunks_written == 0
    (root / "docs/a.md").unlink()
    gone = await ingest_source(database, src, HashEmbedder())
    assert gone.documents_deleted == 1


async def test_search_returns_scored_passages(kb_client, make_token: TokenFactory) -> None:  # type: ignore[no-untyped-def]
    client, _, suffix = kb_client
    r = await client.post(
        "/v1/kb/search",
        json={"query": "How do I decay the learning rate with a scheduler?", "sources": [f"torch{suffix}"]},
        headers=auth(make_token),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    top = body["passages"][0]
    assert top["path"] == "optim.md" and top["source_slug"] == f"torch{suffix}"
    assert top["url"] == f"https://torch{suffix}.test/optim/"
    assert top["heading_path"] == "Optimizers › Learning rate schedulers"
    assert top["semantic_rank"] is not None and top["rrf_score"] > 0
    assert 0 < top["relevance"] <= 1
    assert body["confidence"]["kind"] == "retrieval"
    assert all(p["source_slug"] == f"torch{suffix}" for p in body["passages"])  # filter applied


async def test_ask_answers_and_records_history(kb_client, make_token: TokenFactory) -> None:  # type: ignore[no-untyped-def]
    client, gen, suffix = kb_client
    uid = new_user_id()
    r = await client.post(
        "/v1/kb/ask",
        json={"query": "How do I evaluate a model with k-fold cross_val_score?", "sources": [f"sk{suffix}"]},
        headers=auth(make_token, uid),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "answered" and gen.calls == 1
    assert body["answer"]["segments"][0]["citations"][0]["verified"] is True
    assert body["confidence"]["kind"] == "answer"
    assert body["confidence"]["components"]["citation_coverage"] == 1.0
    assert body["passages"][0]["path"] == "cv.md"
    assert body["usage"]["input_tokens"] == 10 and "total" in body["usage"]["timings_ms"]

    hist = (await client.get("/v1/kb/history", headers=auth(make_token, uid))).json()
    assert [h["id"] for h in hist] == [body["id"]]
    detail = await client.get(f"/v1/kb/history/{body['id']}", headers=auth(make_token, uid))
    assert detail.status_code == 200 and detail.json()["answer"] == body["answer"]


async def test_irrelevant_question_is_refused_without_generation(kb_client, make_token: TokenFactory) -> None:  # type: ignore[no-untyped-def]
    client, gen, suffix = kb_client
    r = await client.post(
        "/v1/kb/ask",
        json={
            "query": "What is the best sourdough bread recipe?",
            "sources": [f"torch{suffix}", f"sk{suffix}"],
        },
        headers=auth(make_token),
    )
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "refused" and body["answer"] is None
    assert "does not contain documentation relevant enough" in body["refusal_reason"]
    assert body["confidence"]["below_refusal_threshold"] is True
    assert gen.calls == 0  # no tokens spent on an unsupported question


async def test_retrieval_only_without_generator(
    verifier: ClerkJWTVerifier, database: Database, corpus: str, make_token: TokenFactory
) -> None:
    svc = KnowledgeService(embedder=HashEmbedder(), reranker=OverlapReranker(), generator=None,
                           thresholds=Thresholds(refuse_below=0.5, support=0.5))  # fmt: skip
    app = create_app(_settings(), verifier=verifier, database=database, knowledge=svc)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            r = await c.post(
                "/v1/kb/ask",
                json={
                    "query": "How do I use DataLoader batching and shuffling?",
                    "sources": [f"torch{corpus}"],
                },
                headers=auth(make_token),
            )
            status_r = await c.get("/v1/kb/status", headers=auth(make_token))
    assert r.json()["status"] == "retrieval_only" and r.json()["passages"]
    assert status_r.json()["generation_enabled"] is False


async def test_history_is_private(kb_client, make_token: TokenFactory) -> None:  # type: ignore[no-untyped-def]
    client, _, suffix = kb_client
    alice = new_user_id()
    r = await client.post(
        "/v1/kb/ask",
        json={"query": "How do I evaluate with cross_val_score?", "sources": [f"sk{suffix}"]},
        headers=auth(make_token, alice),
    )
    qid = r.json()["id"]
    bob = auth(make_token)
    assert (await client.get(f"/v1/kb/history/{qid}", headers=bob)).status_code == 404
    assert (await client.get("/v1/kb/history", headers=bob)).json() == []


async def test_status_lists_sources(kb_client, make_token: TokenFactory) -> None:  # type: ignore[no-untyped-def]
    client, _, suffix = kb_client
    body = (await client.get("/v1/kb/status", headers=auth(make_token))).json()
    mine = {s["slug"]: s for s in body["sources"] if s["slug"].endswith(suffix)}
    assert mine[f"torch{suffix}"]["document_count"] == 2
    assert mine[f"torch{suffix}"]["chunk_count"] >= 2
    assert mine[f"torch{suffix}"]["commit_sha"] == "abc123"
    assert body["generation_enabled"] is True


async def test_validation(kb_client, make_token: TokenFactory) -> None:  # type: ignore[no-untyped-def]
    client, _, _ = kb_client
    h = auth(make_token)
    assert (await client.post("/v1/kb/ask", json={"query": "x"}, headers=h)).status_code == 422
    assert (
        await client.post("/v1/kb/ask", json={"query": "valid?", "sources": ["BAD SLUG"]}, headers=h)
    ).status_code == 422
    assert (
        await client.post("/v1/kb/search", json={"query": "valid?", "top_k": 99}, headers=h)
    ).status_code == 422
    assert (await client.post("/v1/kb/ask", json={"query": "valid question"})).status_code == 401


def test_users_cannot_write_the_corpus(sync_conn_factory) -> None:  # type: ignore[no-untyped-def]
    with sync_conn_factory() as conn, conn.cursor() as cur:
        cur.execute("select set_config('request.jwt.claims', %s, true)", (f'{{"sub": "{new_user_id()}"}}',))
        cur.execute("set local role authenticated")
        cur.execute("select count(*) from kb_chunks")  # readable
        for stmt in (
            "delete from kb_chunks",
            "update kb_sources set license = 'x'",
            "delete from kb_documents",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                cur.execute("savepoint s")
                try:
                    cur.execute(stmt)
                finally:
                    cur.execute("rollback to savepoint s")
