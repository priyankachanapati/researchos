"""Ingestion pipeline: fetch → parse → chunk → embed → store (incremental by checksum).

Runs as a trusted system job (`Database.system_transaction`, service_role) — never from a
user request. Each document is replaced atomically: if its checksum is unchanged it is
skipped; otherwise its old chunks are deleted and the new ones inserted in one transaction.
Documents that disappeared from the source are deleted.
"""

import hashlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import Database
from app.rag.chunker import chunk_document, embedding_text
from app.rag.models import Embedder, vector_literal
from app.rag.parsers import parse_file
from app.rag.sources import FetchedSource, SourceConfig

logger = logging.getLogger("researchos.ingest")

# Bump whenever parsing or chunking changes: it is part of every document checksum, so
# already-ingested documents are rebuilt instead of being skipped as "unchanged".
PIPELINE_VERSION = "2"


@dataclass
class IngestStats:
    slug: str
    commit_sha: str = ""
    files_seen: int = 0
    documents_written: int = 0
    documents_unchanged: int = 0
    documents_deleted: int = 0
    documents_empty: int = 0
    chunks_written: int = 0
    seconds: float = 0.0
    errors: list[str] = field(default_factory=list)


def _include_resolver(fetched: FetchedSource, doc_path: Path) -> Callable[[str], str | None]:
    """Resolve FastAPI-style `{* ../../docs_src/x.py *}` includes, confined to the checkout."""
    checkout = fetched.checkout.resolve()

    def resolve(ref: str) -> str | None:
        target = (doc_path.parent / ref).resolve()
        if not target.is_relative_to(checkout) or not target.is_file():
            return None
        return target.read_text(encoding="utf-8", errors="replace")[:20_000]

    return resolve


async def upsert_source(session: AsyncSession, cfg: SourceConfig, commit_sha: str) -> str:
    row = await session.execute(
        text(
            """
            insert into public.kb_sources
              (slug, name, framework, repo_url, ref, commit_sha, version_label, license, homepage_url)
            values (:slug, :name, :framework, :repo, :ref, :sha, :version, :license, :homepage)
            on conflict (slug) do update set
              name = excluded.name, framework = excluded.framework, repo_url = excluded.repo_url,
              ref = excluded.ref, commit_sha = excluded.commit_sha, version_label = excluded.version_label,
              license = excluded.license, homepage_url = excluded.homepage_url
            returning id
            """
        ),
        {
            "slug": cfg.slug,
            "name": cfg.name,
            "framework": cfg.framework,
            "repo": cfg.repo,
            "ref": cfg.ref,
            "sha": commit_sha,
            "version": cfg.version_label,
            "license": cfg.license,
            "homepage": cfg.homepage,
        },
    )
    return str(row.scalar_one())


async def ingest_source(db: Database, fetched: FetchedSource, embedder: Embedder) -> IngestStats:
    cfg = fetched.config
    stats = IngestStats(slug=cfg.slug, commit_sha=fetched.commit_sha)
    started = time.perf_counter()

    async with db.system_transaction(actor_id="kb-ingest") as s:
        source_id = await upsert_source(s, cfg, fetched.commit_sha)
        existing = {
            r.path: r.checksum
            for r in (
                await s.execute(
                    text("select path, checksum from public.kb_documents where source_id = :sid"),
                    {"sid": source_id},
                )
            ).all()
        }

    seen: set[str] = set()
    for rel, path in fetched.files():
        stats.files_seen += 1
        seen.add(rel)
        raw = path.read_bytes()
        checksum = hashlib.sha256(raw + f"{cfg.version_label}|{PIPELINE_VERSION}".encode()).hexdigest()
        if existing.get(rel) == checksum:
            stats.documents_unchanged += 1
            continue
        try:
            doc = parse_file(path, rel_path=rel, include_resolver=_include_resolver(fetched, path))
        except Exception as exc:  # one bad file must not abort the source
            stats.errors.append(f"{rel}: {type(exc).__name__}: {exc}")
            logger.warning("parse failed for %s/%s: %s", cfg.slug, rel, exc)
            continue
        chunks = chunk_document(doc) if doc else []
        if not chunks:
            stats.documents_empty += 1
            continue
        vectors = embedder.embed_passages([embedding_text(doc.title, c) for c in chunks])  # type: ignore[union-attr]

        async with db.system_transaction(actor_id="kb-ingest") as s:
            await s.execute(
                text("delete from public.kb_documents where source_id = :sid and path = :path"),
                {"sid": source_id, "path": rel},
            )
            doc_id = (
                await s.execute(
                    text(
                        """insert into public.kb_documents (source_id, path, url, title, checksum, chunk_count)
                           values (:sid, :path, :url, :title, :checksum, :n) returning id"""
                    ),
                    {
                        "sid": source_id,
                        "path": rel,
                        "url": cfg.page_url(rel),
                        "title": doc.title,  # type: ignore[union-attr]
                        "checksum": checksum,
                        "n": len(chunks),
                    },
                )
            ).scalar_one()
            await s.execute(
                text(
                    """insert into public.kb_chunks
                         (document_id, source_id, chunk_index, heading_path, content, token_estimate, has_code, embedding)
                       values (:doc, :sid, :idx, :heading, :content, :tokens, :code, cast(:emb as extensions.halfvec))"""
                ),
                [
                    {
                        "doc": doc_id,
                        "sid": source_id,
                        "idx": c.index,
                        "heading": c.heading_path,
                        "content": c.content,
                        "tokens": c.token_estimate,
                        "code": c.has_code,
                        "emb": vector_literal(v),
                    }
                    for c, v in zip(chunks, vectors, strict=True)
                ],
            )
        stats.documents_written += 1
        stats.chunks_written += len(chunks)

    async with db.system_transaction(actor_id="kb-ingest") as s:
        gone = [p for p in existing if p not in seen]
        if gone:
            await s.execute(
                text("delete from public.kb_documents where source_id = :sid and path = any(:paths)"),
                {"sid": source_id, "paths": gone},
            )
        stats.documents_deleted = len(gone)
        await s.execute(
            text(
                """update public.kb_sources set
                     document_count = (select count(*) from public.kb_documents where source_id = :sid),
                     chunk_count = (select count(*) from public.kb_chunks where source_id = :sid),
                     last_ingested_at = now()
                   where id = :sid"""
            ),
            {"sid": source_id},
        )
    stats.seconds = round(time.perf_counter() - started, 1)
    return stats
