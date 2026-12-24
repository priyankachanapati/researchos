"""Literature and synthesis stages of the research workflow (Phase 4).

Literature stage (`run_literature`):
  A. search   — every plan query × every database; each request logged (literature_searches)
  B. rank     — cosine(question, title+abstract) with the local embedding model
  C. verify   — DOI at Crossref / arXiv id at arXiv, title must match; unverified → excluded
  D. text     — open-access PDF → PyMuPDF → chunks + embeddings (paper_chunks); else abstract
  E. analyse  — Literature agent per paper; every quote located in the text (evidence_items)
  F. rules    — LIT-* evaluated on the result; blocking failures stop the run with a reason

Synthesis stage (`run_synthesis`): verified quotes + passages retrieved per sub-question
from the project's literature index → Synthesis agent → SYN-* rules, repair, deterministic
fixes → versioned synthesis with claims linked to evidence.

Resumability: each step checks what this run already stored (search results, chunks,
per-paper analyses) and skips it, so a retried job — after a crash or a rate limit —
continues instead of starting over. LLM calls happen outside database transactions.
"""

import asyncio
import logging
import math
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from sqlalchemy import func, or_, select, text, update

from app.agents import literature as lit_agent
from app.agents import synthesis as syn_agent
from app.agents.planning import ResearchPlanDraft
from app.db.models import (
    Claim,
    ClaimEvidence,
    EvidenceItem,
    LiteratureSearch,
    Paper,
    PaperAnalysis,
    ProjectPaper,
    ResearchStage,
    Synthesis,
)
from app.db.session import Database
from app.literature import fulltext
from app.literature.sources import (
    USER_AGENT,
    ArxivSource,
    CandidatePaper,
    MetadataVerifier,
    OpenAlexSource,
    ScholarlySource,
    SemanticScholarSource,
    SourceError,
    Verification,
    merge_candidates,
)
from app.llm.client import CallRecord, LLMCallError, Meter, StructuredLLM
from app.orchestration import store
from app.orchestration.store import RunRef
from app.rag.models import Embedder, vector_literal
from app.symbolic.engine import Evaluation, RuleEngine

logger = logging.getLogger("researchos.literature")

LIT = ResearchStage.literature
SYN = ResearchStage.synthesis
LLM_RETRY_WAITS = (20.0, 45.0)  # extra tries per paper when both providers are rate-limited
MAX_EVIDENCE = 45
PASSAGES_PER_SUBQUESTION = 3
EXCLUDED_KEPT = 15


class LiteratureError(ValueError):
    """A blocking literature rule failed: the run stops with this explanation (permanent)."""


class Verifier(Protocol):
    async def verify(self, paper: CandidatePaper) -> Verification: ...


@dataclass
class LiteratureConfig:
    results_per_query: int = 8
    max_queries: int = 6
    max_papers: int = 8
    min_relevance: float = 0.55
    max_pdf_bytes: int = 25 * 1024 * 1024
    max_pages: int = 40
    passages_per_paper: int = 6


@dataclass
class LiteratureToolkit:
    sources: list[ScholarlySource]
    verifier: Verifier
    fetch_pdf: Callable[[str], Awaitable[bytes]]
    embedder_factory: Callable[[], Embedder]
    config: LiteratureConfig = field(default_factory=LiteratureConfig)
    llm_retry_waits: Sequence[float] = LLM_RETRY_WAITS
    _embedder: Embedder | None = None

    def embedder(self) -> Embedder:
        if self._embedder is None:
            self._embedder = self.embedder_factory()
        return self._embedder


def build_toolkit(settings: Any, client: httpx.AsyncClient) -> LiteratureToolkit:
    from app.rag.models import default_embedder

    def secret(value: Any) -> str | None:
        return value.get_secret_value() if value is not None else None

    arxiv = ArxivSource(client)
    sources: list[ScholarlySource] = [
        arxiv,
        SemanticScholarSource(client, api_key=secret(settings.semantic_scholar_api_key)),
        OpenAlexSource(
            client, api_key=secret(settings.openalex_api_key), contact_email=settings.scholarly_contact_email
        ),
    ]
    cfg = LiteratureConfig(
        results_per_query=settings.lit_results_per_query,
        max_queries=settings.lit_max_queries,
        max_papers=settings.lit_max_papers,
        min_relevance=settings.lit_min_relevance,
        max_pdf_bytes=settings.lit_max_pdf_mb * 1024 * 1024,
        max_pages=settings.lit_max_pages,
        passages_per_paper=settings.lit_passages_per_paper,
    )

    async def fetch(url: str) -> bytes:
        return await fulltext.fetch_pdf(client, url, max_bytes=cfg.max_pdf_bytes)

    return LiteratureToolkit(
        sources=sources,
        verifier=MetadataVerifier(client, arxiv),
        fetch_pdf=fetch,
        embedder_factory=lambda: default_embedder(str(settings.model_cache_dir)),
        config=cfg,
    )


def http_client(contact_email: str | None = None) -> httpx.AsyncClient:
    ua = USER_AGENT if not contact_email else f"{USER_AGENT} mailto:{contact_email}"
    return httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0), headers={"User-Agent": ua})


Emit = Callable[..., Awaitable[None]]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def paper_ref(authors: Sequence[Any], year: int | None) -> str:
    names = [str(a.get("name") or "") if isinstance(a, dict) else str(a) for a in authors]
    names = [n for n in names if n.strip()]
    first = names[0].split()[-1] if names else "Unknown"
    tail = " et al." if len(names) > 2 else (f" & {names[1].split()[-1]}" if len(names) == 2 else "")
    return f"{first}{tail} ({year or 'n.d.'})"


def capturing(meter: Meter) -> tuple[Meter, list[CallRecord]]:
    """Wrap a meter to also remember the call records (to know which model answered)."""
    records: list[CallRecord] = []

    async def wrapped(rec: CallRecord) -> None:
        records.append(rec)
        await meter(rec)

    return wrapped, records


def answered_by(records: list[CallRecord], fallback: str) -> str:
    ok = [r for r in records if r.status == "ok"]
    return f"{ok[-1].provider}/{ok[-1].model}" if ok else fallback


@dataclass
class ReviewSummary:
    """Target of the LIT-* rules."""

    included: list[dict[str, Any]]
    analysed: int
    quotes_total: int
    quotes_unverified: int
    databases_with_results: set[str]
    full_text: int


# ============================================================================ literature


async def run_literature(
    *,
    db: Database,
    llm: StructuredLLM,
    rules: RuleEngine,
    toolkit: LiteratureToolkit,
    ref: RunRef,
    stage_id: uuid.UUID,
    plan: ResearchPlanDraft,
    question: str,
) -> ReviewSummary:
    async def emit(type_: str, message: str, payload: dict[str, Any] | None = None) -> None:
        async with db.system_transaction(actor_type="agent", actor_id=lit_agent.AGENT) as s:
            await store.emit(
                s, ref, agent=lit_agent.AGENT, type=type_, stage=LIT, message=message, payload=payload or {}
            )

    embedder = await asyncio.to_thread(toolkit.embedder)
    q_vec = await asyncio.to_thread(embedder.embed_query, question)

    async with db.system_transaction() as s:
        already = await s.scalar(
            select(func.count()).select_from(ProjectPaper).where(ProjectPaper.run_id == ref.run_id)
        )
    if not already:
        await _search_and_select(db, toolkit, ref, plan, q_vec, emit)

    async with db.system_transaction() as s:
        rows = (
            await s.execute(
                select(ProjectPaper, Paper)
                .join(Paper, Paper.id == ProjectPaper.paper_id)
                .where(ProjectPaper.run_id == ref.run_id, ProjectPaper.included)
                .order_by(ProjectPaper.rank)
            )
        ).all()
        done = set(
            (await s.scalars(select(PaperAnalysis.paper_id).where(PaperAnalysis.run_id == ref.run_id))).all()
        )
    included = [(pp, p) for pp, p in rows]
    sub_questions = [q.question for q in plan.sub_questions]

    for i, (_pp, paper) in enumerate(included, start=1):
        if paper.id in done:
            continue
        await _ensure_text(db, toolkit, embedder, paper.id, emit)
        await _analyse(
            db, llm, toolkit, ref, stage_id, paper.id, question, sub_questions, q_vec, emit, i, len(included)
        )

    summary = await _summarise(db, ref)
    evaluations = rules.evaluate("literature_review", summary, {})
    async with db.system_transaction(actor_type="agent", actor_id=lit_agent.AGENT) as s:
        await store.save_evaluations(
            s,
            ref,
            stage_execution_id=stage_id,
            target_type="literature_review",
            target_id=stage_id,
            evaluations=evaluations,
        )
    blocking = [e for e in evaluations if e.blocking]
    if blocking:
        raise LiteratureError(" ".join(f"{e.rule.id}: {e.explanation}" for e in blocking))
    flagged = [e.rule.id for e in evaluations if not e.passed]
    await emit(
        "literature.completed",
        f"Literature review: {summary.analysed} papers analysed, "
        f"{summary.quotes_total - summary.quotes_unverified} verified quotes"
        + (f" · flagged {', '.join(flagged)}" if flagged else " · all checks passed"),
        {"analysed": summary.analysed, "flagged": flagged},
    )
    return summary


async def _search_and_select(
    db: Database,
    toolkit: LiteratureToolkit,
    ref: RunRef,
    plan: ResearchPlanDraft,
    q_vec: list[float],
    emit: Callable[[str, str, dict[str, Any] | None], Awaitable[None]],
) -> None:
    cfg = toolkit.config
    queries = list(dict.fromkeys(q.strip() for q in plan.search_queries if q.strip()))[: cfg.max_queries]
    await emit(
        "literature.search_started",
        f"Searching {len(toolkit.sources)} databases with {len(queries)} queries",
        {"queries": queries, "sources": [src.name for src in toolkit.sources]},
    )
    logs: list[dict[str, Any]] = []

    async def run_source(src: ScholarlySource) -> list[CandidatePaper]:
        found: list[CandidatePaper] = []
        for q in queries:
            t0 = time.perf_counter()
            try:
                res = await src.search(q, cfg.results_per_query)
                found.extend(res)
                logs.append(
                    {
                        "source": src.name,
                        "query": q,
                        "status": "ok",
                        "result_count": len(res),
                        "latency_ms": round((time.perf_counter() - t0) * 1000),
                    }
                )
            except (SourceError, httpx.HTTPError, ValueError) as exc:
                logs.append(
                    {
                        "source": src.name,
                        "query": q,
                        "status": "error",
                        "error": str(exc)[:300],
                        "latency_ms": round((time.perf_counter() - t0) * 1000),
                    }
                )
        return found

    batches = await asyncio.gather(*(run_source(src) for src in toolkit.sources))
    candidates = merge_candidates([c for batch in batches for c in batch])
    per_source = {
        src.name: sum(1 for x in logs if x["source"] == src.name and x["status"] == "ok")
        for src in toolkit.sources
    }

    # rank by semantic similarity of title + abstract to the research question
    embedder = toolkit.embedder()
    texts = [f"{c.title}. {c.abstract or ''}"[:2000] for c in candidates]
    vecs = await asyncio.to_thread(embedder.embed_passages, texts) if texts else []
    scored = sorted(
        ((round(cosine(q_vec, v), 4), c) for c, v in zip(candidates, vecs, strict=True)),
        key=lambda x: (-x[0], -(x[1].citation_count or 0)),
    )

    decisions: list[tuple[CandidatePaper, float, bool, str, Verification | None]] = []
    verified_count = 0
    attempts = 0
    for relevance, cand in scored:
        if verified_count >= cfg.max_papers:
            decisions.append(
                (cand, relevance, False, f"beyond the top {cfg.max_papers} verified papers", None)
            )
            continue
        if relevance < cfg.min_relevance:
            decisions.append(
                (cand, relevance, False, f"relevance {relevance:.2f} below {cfg.min_relevance:.2f}", None)
            )
            continue
        if attempts >= cfg.max_papers * 3:
            decisions.append((cand, relevance, False, "verification budget exhausted", None))
            continue
        attempts += 1
        verification = await toolkit.verifier.verify(cand)
        if verification.verified:
            verified_count += 1
            decisions.append(
                (
                    cand,
                    relevance,
                    True,
                    f"verified via {verification.method}; relevance {relevance:.2f}",
                    verification,
                )
            )
        else:
            decisions.append(
                (cand, relevance, False, f"metadata not verified: {verification.detail}", verification)
            )

    kept = [d for d in decisions if d[2]] + [d for d in decisions if not d[2]][:EXCLUDED_KEPT]
    async with db.system_transaction(actor_type="agent", actor_id=lit_agent.AGENT) as s:
        for entry in logs:
            s.add(
                LiteratureSearch(project_id=ref.project_id, owner_id=ref.owner_id, run_id=ref.run_id, **entry)
            )
        # earlier runs' papers stay visible as history but leave the active evidence base
        await s.execute(
            update(ProjectPaper)
            .where(
                ProjectPaper.project_id == ref.project_id,
                ProjectPaper.run_id != ref.run_id,
                ProjectPaper.included,
            )
            .values(included=False, inclusion_reason="superseded by a newer literature search")
        )
        for rank, (cand, relevance, include, reason, checked) in enumerate(kept, start=1):
            paper = await _upsert_paper(s, cand, checked)
            await _upsert_project_paper(s, ref, paper.id, relevance, rank, include, reason, cand.found_by)
    ok = sum(1 for x in logs if x["status"] == "ok")
    await emit(
        "literature.papers_selected",
        f"{len(candidates)} unique papers found ({ok}/{len(logs)} searches succeeded); "
        f"{verified_count} verified and included",
        {"candidates": len(candidates), "included": verified_count, "searches_ok": per_source},
    )


async def _upsert_paper(s: Any, cand: CandidatePaper, verification: Verification | None) -> Paper:
    conds = [Paper.dedupe_key == cand.dedupe_key]
    if cand.doi:
        conds.append(func.lower(Paper.doi) == cand.doi)
    if cand.arxiv_id:
        conds.append(Paper.arxiv_id == cand.arxiv_id)
    paper: Paper | None = await s.scalar(select(Paper).where(or_(*conds)).limit(1))
    authors = [{"name": a} for a in cand.authors[:50]]
    if paper is None:
        title = fulltext.strip_control_chars(cand.title)[:1000]
        paper = Paper(dedupe_key=cand.dedupe_key, title=title, sources=[])
        s.add(paper)
    for attr in (
        "doi",
        "arxiv_id",
        "s2_id",
        "openalex_id",
        "year",
        "venue",
        "url",
        "pdf_url",
        "license",
        "citation_count",
    ):
        value = getattr(cand, attr)
        if value not in (None, "") and getattr(paper, attr, None) in (None, ""):
            setattr(paper, attr, value)
    if cand.abstract and (not paper.abstract or len(cand.abstract) > len(paper.abstract or "")):
        paper.abstract = fulltext.strip_control_chars(cand.abstract)[:10000]
    if not paper.authors:
        paper.authors = authors
    paper.open_access = bool(paper.open_access) or cand.open_access
    paper.sources = sorted(set(paper.sources or []) | {f["source"] for f in cand.found_by})
    if verification is not None and (verification.verified or not paper.metadata_verified):
        paper.metadata_verified = verification.verified
        paper.verification = verification.to_dict()
    await s.flush()
    return paper


async def _upsert_project_paper(
    s: Any,
    ref: RunRef,
    paper_id: uuid.UUID,
    relevance: float,
    rank: int,
    include: bool,
    reason: str,
    found_by: list[dict[str, str]],
) -> None:
    row = await s.get(ProjectPaper, (ref.project_id, paper_id))
    values = {
        "run_id": ref.run_id,
        "relevance": relevance,
        "rank": rank,
        "included": include,
        "inclusion_reason": reason[:500],
        "found_by": found_by[:20],
    }
    if row is None:
        s.add(ProjectPaper(project_id=ref.project_id, paper_id=paper_id, owner_id=ref.owner_id, **values))
    else:
        for k, v in values.items():
            setattr(row, k, v)
    await s.flush()


async def _ensure_text(
    db: Database,
    toolkit: LiteratureToolkit,
    embedder: Embedder,
    paper_id: uuid.UUID,
    emit: Callable[[str, str, dict[str, Any] | None], Awaitable[None]],
) -> None:
    async with db.system_transaction() as s:
        paper = await s.get(Paper, paper_id)
        assert paper is not None
        if paper.fulltext_status != "pending":
            return
        pdf_url, abstract, title, oa = paper.pdf_url, paper.abstract, paper.title, paper.open_access

    status, digest, pages, chunks = "abstract_only", None, None, []
    note = "no open-access PDF"
    if pdf_url and oa:
        try:
            data = await toolkit.fetch_pdf(pdf_url)
            blocks, pages = await asyncio.to_thread(fulltext.extract_blocks, data, toolkit.config.max_pages)
            chunks = fulltext.chunk_blocks(blocks, abstract)
            if len(chunks) > (1 if abstract else 0):
                status, digest = "full_text", fulltext.sha256(data)
            else:
                note = "PDF had no extractable text"
        except (fulltext.FetchError, httpx.HTTPError, RuntimeError, ValueError) as exc:
            note = f"PDF unavailable ({str(exc)[:120]})"
            chunks = []
    if status != "full_text":
        chunks = [fulltext.PaperChunk(0, "Abstract", None, abstract)] if abstract else []
        if not chunks:
            status = "failed"
    vectors = (
        await asyncio.to_thread(
            embedder.embed_passages, [f"{title}\n{c.section}\n{c.content}" for c in chunks]
        )
        if chunks
        else []
    )

    async with db.system_transaction(actor_type="agent", actor_id=lit_agent.AGENT) as s:
        paper = await s.get(Paper, paper_id, with_for_update=True)
        assert paper is not None
        if paper.fulltext_status != "pending":  # another run filled it meanwhile
            return
        for c, vec in zip(chunks, vectors, strict=True):
            await s.execute(
                text(
                    "insert into public.paper_chunks "
                    "(paper_id, chunk_index, section, page, content, token_estimate, embedding) "
                    "values (:p, :i, :sec, :page, :c, :t, cast(:v as extensions.halfvec))"
                ),
                {
                    "p": paper_id,
                    "i": c.index,
                    "sec": fulltext.strip_control_chars(c.section)[:200],
                    "page": c.page,
                    "c": fulltext.strip_control_chars(c.content),  # PostgreSQL text rejects NUL
                    "t": c.token_estimate,
                    "v": vector_literal(vec),
                },
            )
        paper.fulltext_status = status
        paper.fulltext_sha256 = digest
        paper.page_count = pages
    await emit(
        "literature.text_ready",
        f"{title[:90]}: "
        + (
            {
                "full_text": f"full text, {len(chunks)} passages",
                "abstract_only": f"abstract only ({note})",
                "failed": "no text available",
            }[status]
        ),
        {"paper_id": str(paper_id), "status": status, "chunks": len(chunks)},
    )


async def _analyse(
    db: Database,
    llm: StructuredLLM,
    toolkit: LiteratureToolkit,
    ref: RunRef,
    stage_id: uuid.UUID,
    paper_id: uuid.UUID,
    question: str,
    sub_questions: list[str],
    q_vec: list[float],
    emit: Callable[[str, str, dict[str, Any] | None], Awaitable[None]],
    index: int,
    total: int,
) -> None:
    k = toolkit.config.passages_per_paper
    async with db.system_transaction() as s:
        paper = await s.get(Paper, paper_id)
        assert paper is not None
        rows = (
            await s.execute(
                text(
                    "(select id, section, page, content, chunk_index from public.paper_chunks "
                    " where paper_id = :p and section = 'Abstract' order by chunk_index limit 1) "
                    "union "
                    "(select id, section, page, content, chunk_index from public.paper_chunks "
                    " where paper_id = :p and section <> 'Abstract' "
                    " order by embedding operator(extensions.<=>) cast(:v as extensions.halfvec) limit :k)"
                ),
                {"p": paper_id, "v": vector_literal(q_vec), "k": k},
            )
        ).all()
        meta = (
            paper.title,
            [a.get("name", "") for a in paper.authors],
            paper.year,
            paper.venue,
            paper.fulltext_status,
        )
    rows = sorted(rows, key=lambda r: r.chunk_index)
    passages = [lit_agent.PassageRef(f"P{i}", r.id, r.page, r.content) for i, r in enumerate(rows, start=1)]
    title = meta[0]

    if not passages:
        await _store_failed_analysis(db, ref, paper_id, "No abstract or full text was available.")
        await emit(
            "literature.paper_skipped",
            f"[{index}/{total}] {title[:90]}: no text to analyse",
            {"paper_id": str(paper_id)},
        )
        return

    result: lit_agent.AnalysisResult | None = None
    error = ""
    meter, used = capturing(store.make_meter(db, ref, stage_id, LIT))
    for wait in (0.0, *toolkit.llm_retry_waits):
        if wait:
            await asyncio.sleep(wait)
        try:
            result = await lit_agent.analyse_paper(
                llm=llm,
                meter=meter,
                question=question,
                sub_questions=sub_questions,
                title=title,
                authors=meta[1],
                year=meta[2],
                venue=meta[3],
                passages=passages,
            )
            break
        except LLMCallError as exc:
            error = str(exc)
            if not exc.retryable:
                break
    if result is None:
        await _store_failed_analysis(db, ref, paper_id, error[:1000])
        await emit(
            "literature.paper_failed",
            f"[{index}/{total}] {title[:90]}: analysis failed ({error[:160]})",
            {"paper_id": str(paper_id)},
        )
        return

    d = result.draft
    async with db.system_transaction(actor_type="agent", actor_id=lit_agent.AGENT) as s:
        analysis = PaperAnalysis(
            project_id=ref.project_id,
            owner_id=ref.owner_id,
            run_id=ref.run_id,
            paper_id=paper_id,
            status="ok",
            methodology=d.methodology,
            conclusions=d.conclusions,
            relevance_note=d.relevance,
            based_on="full_text" if meta[4] == "full_text" else "abstract",
            model=answered_by(used, llm.model),
        )
        s.add(analysis)
        await s.flush()
        findings: list[dict[str, Any]] = []
        limitations: list[dict[str, Any]] = []
        for q in result.quotes:
            ev = EvidenceItem(
                project_id=ref.project_id,
                owner_id=ref.owner_id,
                run_id=ref.run_id,
                paper_id=paper_id,
                analysis_id=analysis.id,
                chunk_id=q.chunk_id,
                kind=q.kind,
                quote=q.quote[:2000],
                page=q.page,
                char_start=q.char_start,
                char_end=q.char_end,
                verified=q.verified,
            )
            s.add(ev)
            await s.flush()
            item = {
                "statement": q.statement,
                "quote": q.quote,
                "verified": q.verified,
                "evidence_id": str(ev.id),
                "page": q.page,
            }
            if q.kind == "finding_quote":
                findings.append(item)
            else:
                limitations.append({**item, "stated_by_authors": q.stated_by_authors})
        analysis.findings = findings
        analysis.limitations = limitations
    verified = sum(q.verified for q in result.quotes)
    await emit(
        "literature.paper_analysed",
        f"[{index}/{total}] {title[:90]}: {len(d.findings)} findings, {len(d.limitations)} limitations, "
        f"{verified}/{len(result.quotes)} quotes verified",
        {"paper_id": str(paper_id), "verified": verified, "quotes": len(result.quotes)},
    )


async def _store_failed_analysis(db: Database, ref: RunRef, paper_id: uuid.UUID, error: str) -> None:
    async with db.system_transaction(actor_type="agent", actor_id=lit_agent.AGENT) as s:
        s.add(
            PaperAnalysis(
                project_id=ref.project_id,
                owner_id=ref.owner_id,
                run_id=ref.run_id,
                paper_id=paper_id,
                status="failed",
                error=error or "analysis failed",
            )
        )


async def _summarise(db: Database, ref: RunRef) -> ReviewSummary:
    async with db.system_transaction() as s:
        included = (
            await s.execute(
                select(Paper.title, Paper.metadata_verified, Paper.fulltext_status)
                .join(ProjectPaper, ProjectPaper.paper_id == Paper.id)
                .where(ProjectPaper.run_id == ref.run_id, ProjectPaper.included)
            )
        ).all()
        analysed = await s.scalar(
            select(func.count())
            .select_from(PaperAnalysis)
            .where(PaperAnalysis.run_id == ref.run_id, PaperAnalysis.status == "ok")
        )
        q_total = await s.scalar(
            select(func.count())
            .select_from(EvidenceItem)
            .where(EvidenceItem.run_id == ref.run_id, EvidenceItem.kind != "passage")
        )
        q_bad = await s.scalar(
            select(func.count())
            .select_from(EvidenceItem)
            .where(
                EvidenceItem.run_id == ref.run_id,
                EvidenceItem.kind != "passage",
                EvidenceItem.verified.is_(False),
            )
        )
        dbs = (
            await s.scalars(
                select(LiteratureSearch.source)
                .where(
                    LiteratureSearch.run_id == ref.run_id,
                    LiteratureSearch.purpose == "review",
                    LiteratureSearch.status == "ok",
                    LiteratureSearch.result_count > 0,
                )
                .distinct()
            )
        ).all()
    return ReviewSummary(
        included=[{"title": t, "verified": v} for t, v, _ in included],
        analysed=int(analysed or 0),
        quotes_total=int(q_total or 0),
        quotes_unverified=int(q_bad or 0),
        databases_with_results=set(dbs),
        full_text=sum(1 for _, _, f in included if f == "full_text"),
    )


# ============================================================================ synthesis


async def run_synthesis(
    *,
    db: Database,
    llm: StructuredLLM,
    rules: RuleEngine,
    toolkit: LiteratureToolkit,
    ref: RunRef,
    stage_id: uuid.UUID,
    plan: ResearchPlanDraft,
    question: str,
    on_repair: Callable[[int, list[Evaluation]], Awaitable[None]] | None = None,
) -> Synthesis:
    embedder = await asyncio.to_thread(toolkit.embedder)
    async with db.system_transaction(actor_type="agent", actor_id=syn_agent.AGENT) as s:
        quotes = (
            await s.execute(
                select(EvidenceItem, Paper.authors, Paper.year)
                .join(Paper, Paper.id == EvidenceItem.paper_id)
                .where(
                    EvidenceItem.run_id == ref.run_id, EvidenceItem.verified, EvidenceItem.kind != "passage"
                )
                .order_by(EvidenceItem.created_at)
            )
        ).all()
        included_papers = int(
            await s.scalar(
                select(func.count())
                .select_from(ProjectPaper)
                .where(ProjectPaper.run_id == ref.run_id, ProjectPaper.included)
            )
            or 0
        )
        # passages retrieved per sub-question from this project's literature index
        existing_passages = {
            e.chunk_id: e
            for e in (
                await s.scalars(
                    select(EvidenceItem).where(
                        EvidenceItem.run_id == ref.run_id, EvidenceItem.kind == "passage"
                    )
                )
            ).all()
        }
        quoted_chunks = {row[0].chunk_id for row in quotes if row[0].chunk_id is not None}
        passage_items: list[tuple[EvidenceItem, list[Any], int | None]] = []
        for sq in plan.sub_questions:
            vec = await asyncio.to_thread(embedder.embed_query, sq.question)
            hits = (
                await s.execute(
                    text(
                        "select h.chunk_id, c.paper_id, c.content, c.page, p.authors, p.year "
                        "  from public.paper_hybrid_search(:proj, cast(:v as extensions.halfvec), :q, :n) h "
                        "  join public.paper_chunks c on c.id = h.chunk_id "
                        "  join public.papers p on p.id = c.paper_id "
                        " order by h.rrf_score desc"
                    ),
                    {
                        "proj": ref.project_id,
                        "v": vector_literal(vec),
                        "q": sq.question,
                        "n": PASSAGES_PER_SUBQUESTION,
                    },
                )
            ).all()
            for h in hits:
                if h.chunk_id in quoted_chunks:
                    continue
                ev = existing_passages.get(h.chunk_id)
                if ev is None:
                    ev = EvidenceItem(
                        project_id=ref.project_id,
                        owner_id=ref.owner_id,
                        run_id=ref.run_id,
                        paper_id=h.paper_id,
                        chunk_id=h.chunk_id,
                        kind="passage",
                        quote=h.content[:700],
                        page=h.page,
                        char_start=0,
                        char_end=min(len(h.content), 700),
                        verified=True,
                    )
                    s.add(ev)
                    await s.flush()
                    existing_passages[h.chunk_id] = ev
                if all(p[0].id != ev.id for p in passage_items):
                    passage_items.append((ev, h.authors, h.year))

    # the same sentence may be extracted twice (e.g. as a finding and a limitation): keep one
    seen_text: set[tuple[uuid.UUID, str]] = set()
    ordered: list[tuple[EvidenceItem, Any, int | None]] = []
    for ev, authors, year in [(row[0], row[1], row[2]) for row in quotes] + passage_items:
        key = (ev.paper_id, " ".join(ev.quote.lower().split()))
        if key in seen_text:
            continue
        seen_text.add(key)
        ordered.append((ev, authors, year))
    ordered = ordered[:MAX_EVIDENCE]
    labels: dict[str, uuid.UUID] = {}
    evidence: list[syn_agent.EvidenceForPrompt] = []
    for i, (ev, authors, year) in enumerate(ordered, start=1):
        label = f"E{i}"
        labels[label] = ev.id
        evidence.append(
            syn_agent.EvidenceForPrompt(
                label, str(ev.paper_id), paper_ref(authors, year), ev.kind, ev.quote[:700]
            )
        )
    if not evidence:
        raise LiteratureError("No verified evidence is available to synthesise.")

    syn_meter, syn_used = capturing(store.make_meter(db, ref, stage_id, SYN))
    result = await syn_agent.run_synthesis_agent(
        llm=llm,
        rules=rules,
        meter=syn_meter,
        question=question,
        sub_questions=[(q.id, q.question) for q in plan.sub_questions],
        evidence=evidence,
        included_papers=included_papers,
        on_repair=on_repair,
    )
    d = result.draft
    async with db.system_transaction(actor_type="agent", actor_id=syn_agent.AGENT) as s:
        version = (
            int(
                await s.scalar(
                    select(func.coalesce(func.max(Synthesis.version), 0)).where(
                        Synthesis.project_id == ref.project_id
                    )
                )
                or 0
            )
            + 1
        )
        synthesis = Synthesis(
            project_id=ref.project_id,
            owner_id=ref.owner_id,
            run_id=ref.run_id,
            version=version,
            content={
                "overview": d.overview,
                "themes": [t.model_dump() for t in d.themes],
                "open_questions": d.open_questions,
                "actions": result.actions,
                "repairs": result.repairs,
                "evidence_count": len(evidence),
            },
            rules_passed=result.passed,
            model=answered_by(syn_used, llm.model),
        )
        s.add(synthesis)
        await s.flush()
        for pos, (claim, proposed) in enumerate(zip(d.claims, result.proposed_types, strict=True), start=1):
            row = Claim(
                synthesis_id=synthesis.id,
                project_id=ref.project_id,
                owner_id=ref.owner_id,
                position=pos,
                text=claim.text,
                claim_type=claim.claim_type,
                proposed_type=proposed,
                sub_question_ids=claim.sub_question_ids,
            )
            s.add(row)
            await s.flush()
            seen: set[uuid.UUID] = set()
            for e in claim.evidence:
                eid = labels.get(e.id)
                if eid is None or eid in seen:
                    continue
                seen.add(eid)
                s.add(ClaimEvidence(claim_id=row.id, evidence_id=eid, owner_id=ref.owner_id, stance=e.stance))
        await store.save_evaluations(
            s,
            ref,
            stage_execution_id=stage_id,
            target_type="synthesis",
            target_id=synthesis.id,
            evaluations=result.evaluations,
        )
    return synthesis
