"""Gap identification stage (Phase 5).

1. Evidence: verified quotes from the synthesis run (author-stated limitations first, marked),
   plus the synthesis claims and open questions as non-citable context.
2. Gap agent drafts gaps; GAP-001/005 drive repair rounds, then deterministic fixes.
3. Targeted search per gap ("search-bounded"): its queries × every database, logged in
   literature_searches (purpose = gap_check); papers already in the review are excluded;
   the most similar results are judged by the model: does this work address the gap?
4. Taxonomy assigned by rules (app.agents.gaps.assign_type), recency computed,
   GAP-002/003/004/006 evaluated per gap; everything persisted as a versioned gap set.
"""

import asyncio
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import func, select

from app.agents import gaps as gap_agent
from app.agents.planning import ResearchPlanDraft
from app.db.models import (
    Claim,
    EvidenceItem,
    GapEvidence,
    GapSet,
    LiteratureSearch,
    Paper,
    PaperAnalysis,
    ProjectPaper,
    ResearchGap,
    ResearchStage,
    Synthesis,
)
from app.db.session import Database
from app.literature.sources import CandidatePaper, SourceError, merge_candidates, normalize_title
from app.llm.client import LLMCallError, StructuredLLM
from app.orchestration import store
from app.orchestration.literature_stage import (
    LiteratureError,
    LiteratureToolkit,
    answered_by,
    capturing,
    cosine,
    paper_ref,
)
from app.orchestration.store import RunRef
from app.symbolic.engine import Evaluation, RuleEngine

GAPS = ResearchStage.gaps
MAX_EVIDENCE = 50
RESULTS_PER_QUERY = 5
JUDGED_RESULTS = 6


@dataclass
class FinalGap:
    """Target of the research_gap rules."""

    gap_type: str
    facts: dict[str, Any]
    recency: dict[str, Any]


async def collect_evidence(
    db: Database, ref: RunRef, synthesis_id: uuid.UUID
) -> tuple[list[gap_agent.GapEvidence], list[str], Synthesis]:
    async with db.system_transaction() as s:
        synthesis = await s.get(Synthesis, synthesis_id)
        if synthesis is None:
            raise LiteratureError("The synthesis to identify gaps from is missing.")
        run_id = synthesis.run_id
        rows = (
            await s.execute(
                select(EvidenceItem, Paper.authors, Paper.year)
                .join(Paper, Paper.id == EvidenceItem.paper_id)
                .where(EvidenceItem.run_id == run_id, EvidenceItem.verified)
                .order_by(EvidenceItem.created_at)
            )
        ).all()
        analyses = (await s.scalars(select(PaperAnalysis).where(PaperAnalysis.run_id == run_id))).all()
        claims = (
            await s.scalars(select(Claim).where(Claim.synthesis_id == synthesis_id).order_by(Claim.position))
        ).all()
    author_stated = {
        lim["evidence_id"]
        for a in analyses
        for lim in (a.limitations or [])
        if lim.get("stated_by_authors") and lim.get("verified")
    }
    order = {"limitation_quote": 0, "finding_quote": 1, "method_quote": 2, "passage": 3}
    seen: set[tuple[uuid.UUID, str]] = set()
    items: list[gap_agent.GapEvidence] = []
    for ev, authors, year in sorted(rows, key=lambda r: order.get(r[0].kind, 9)):
        key = (ev.paper_id, " ".join(ev.quote.lower().split()))
        if key in seen:
            continue
        seen.add(key)
        items.append(
            gap_agent.GapEvidence(
                label="",
                evidence_id=str(ev.id),
                paper_key=str(ev.paper_id),
                paper_ref=paper_ref(authors, year),
                year=year,
                kind=ev.kind,
                text=ev.quote[:600],
                author_stated=str(ev.id) in author_stated,
            )
        )
    items = items[:MAX_EVIDENCE]
    for i, item in enumerate(items, start=1):
        item.label = f"E{i}"
    context = [f"{c.claim_type}: {c.text}" for c in claims] + [
        f"open question: {q}" for q in (synthesis.content or {}).get("open_questions", [])
    ]
    return items, context, synthesis


async def novelty_check(
    db: Database,
    llm: StructuredLLM,
    toolkit: LiteratureToolkit,
    ref: RunRef,
    gap: gap_agent.GapDraft,
    known_titles: set[str],
    meter: Any,
) -> gap_agent.NoveltyCheck:
    queries = list(dict.fromkeys(q.strip() for q in gap.search_queries if q.strip()))[:3]
    logs: list[dict[str, Any]] = []

    async def run_source(src: Any) -> list[CandidatePaper]:
        found: list[CandidatePaper] = []
        for q in queries:
            t0 = time.perf_counter()
            try:
                res = await src.search(q, RESULTS_PER_QUERY)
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

    batches = await asyncio.gather(*(run_source(src) for src in toolkit.sources)) if queries else []
    searched_at = datetime.now(UTC).strftime("%Y-%m-%d")
    async with db.system_transaction(actor_type="agent", actor_id=gap_agent.AGENT) as s:
        for entry in logs:
            s.add(
                LiteratureSearch(
                    project_id=ref.project_id,
                    owner_id=ref.owner_id,
                    run_id=ref.run_id,
                    purpose="gap_check",
                    **entry,
                )
            )
    ok = sorted({x["source"] for x in logs if x["status"] == "ok"})
    failed = sorted({x["source"] for x in logs if x["status"] == "error"} - set(ok))
    candidates = [
        c
        for c in merge_candidates([c for b in batches for c in b])
        if normalize_title(c.title) not in known_titles
    ]

    check = gap_agent.NoveltyCheck(queries, ok, failed, searched_at)
    if not candidates:
        return check
    embedder = toolkit.embedder()
    gap_vec = await asyncio.to_thread(embedder.embed_query, f"{gap.title}. {gap.description}")
    vecs = await asyncio.to_thread(
        embedder.embed_passages, [f"{c.title}. {c.abstract or ''}"[:2000] for c in candidates]
    )
    ranked = sorted(zip(candidates, vecs, strict=True), key=lambda x: -cosine(gap_vec, x[1]))[:JUDGED_RESULTS]
    results = [
        {
            "title": c.title,
            "year": c.year,
            "doi": c.doi,
            "arxiv_id": c.arxiv_id,
            "url": c.url,
            "source": c.found_by[0]["source"],
            "similarity": round(cosine(gap_vec, v), 4),
            "abstract": c.abstract,
            "relation": None,
            "addresses": False,
            "reason": "",
        }
        for c, v in ranked
    ]
    try:
        judgement = await llm.parse(
            schema=gap_agent.AddressingJudgement,
            system=gap_agent.JUDGE_PROMPT,
            user=gap_agent.judge_prompt(gap, results),
            agent=gap_agent.AGENT,
            purpose="check_gap_addressed",
            meter=meter,
        )
        for j in judgement.results:
            if 1 <= j.index <= len(results):
                results[j.index - 1]["relation"] = j.relation
                results[j.index - 1]["addresses"] = j.relation == "addresses"
                results[j.index - 1]["reason"] = j.reason[:300]
    except LLMCallError:
        check.judged = False
    for r in results:
        r.pop("abstract", None)
    check.results = results
    return check


async def run_gaps(
    *,
    db: Database,
    llm: StructuredLLM,
    rules: RuleEngine,
    toolkit: LiteratureToolkit,
    ref: RunRef,
    stage_id: uuid.UUID,
    plan: ResearchPlanDraft,
    question: str,
    synthesis_id: uuid.UUID,
    feedback: str | None = None,
    previous_set_id: uuid.UUID | None = None,
    on_repair: Any = None,
) -> GapSet:
    evidence, context, synthesis = await collect_evidence(db, ref, synthesis_id)
    if not evidence:
        raise LiteratureError("No verified evidence is available to identify gaps from.")
    by_label = {e.label: e for e in evidence}
    previous: gap_agent.GapSetDraft | None = None
    if previous_set_id is not None:
        async with db.system_transaction() as s:
            prev_gaps = (
                await s.scalars(
                    select(ResearchGap)
                    .where(ResearchGap.gap_set_id == previous_set_id)
                    .order_by(ResearchGap.position)
                )
            ).all()
        previous = gap_agent.GapSetDraft(
            summary="(previous version)",
            gaps=[
                gap_agent.GapDraft(
                    title=g.title,
                    description=g.description,
                    rationale=g.rationale,
                    proposed_type="inferred"
                    if g.proposed_type not in ("author_reported", "candidate")
                    else g.proposed_type,
                    sub_question_ids=g.sub_question_ids,
                    supporting=[],
                    counter=[],
                    search_queries=[],
                )
                for g in prev_gaps
            ],
        )

    meter, used = capturing(store.make_meter(db, ref, stage_id, GAPS))
    question_block = question + (
        "\n\nSynthesis context:\n" + "\n".join(f"- {c}" for c in context) if context else ""
    )
    result = await gap_agent.run_gap_agent(
        llm=llm,
        rules=rules,
        meter=meter,
        question=question_block,
        sub_questions=[(q.id, q.question) for q in plan.sub_questions],
        evidence=evidence,
        feedback=feedback,
        previous=previous,
        on_repair=on_repair,
    )
    if not result.draft.gaps:
        raise LiteratureError("The gap agent produced no gap backed by evidence.")

    async with db.system_transaction() as s:
        known = {
            normalize_title(t)
            for t in (
                await s.scalars(
                    select(Paper.title)
                    .join(ProjectPaper, ProjectPaper.paper_id == Paper.id)
                    .where(ProjectPaper.project_id == ref.project_id)
                )
            ).all()
        }
    checks: list[gap_agent.NoveltyCheck] = []
    for i, gap in enumerate(result.draft.gaps, start=1):
        check = await novelty_check(db, llm, toolkit, ref, gap, known, meter)
        checks.append(check)
        async with db.system_transaction(actor_type="agent", actor_id=gap_agent.AGENT) as s:
            await store.emit(
                s,
                ref,
                agent=gap_agent.AGENT,
                type="gaps.search_checked",
                stage=GAPS,
                message=f"[{i}/{len(result.draft.gaps)}] {gap.title[:90]}: targeted search in "
                f"{', '.join(check.sources_ok) or 'no database'}; "
                f"{len(check.addressing)} result(s) address it, {len(check.partial)} partly"
                + ("" if check.judged else " (judgement unavailable)"),
                payload={
                    "queries": check.queries,
                    "sources_ok": check.sources_ok,
                    "addressing": len(check.addressing),
                },
            )

    # readable text: internal evidence labels become paper references
    result.draft.summary = gap_agent.cite_labels(result.draft.summary, by_label)
    for g in result.draft.gaps:
        g.description = gap_agent.cite_labels(g.description, by_label)
        g.rationale = gap_agent.cite_labels(g.rationale, by_label)
    current_year = datetime.now(UTC).year
    finals: list[tuple[gap_agent.GapDraft, str, str, dict[str, Any], dict[str, Any], list[Evaluation]]] = []
    for gap, check in zip(result.draft.gaps, checks, strict=True):
        gap_type, reason, facts = gap_agent.assign_type(gap, by_label, check)
        years = [y for x in gap.supporting if x in by_label and (y := by_label[x].year) is not None]
        related = [r["year"] for r in check.results if r.get("year")]
        recency = {
            "latest_supporting_year": max(years) if years else None,
            "latest_related_year": max(related) if related else None,
            "checked_on": check.searched_at,
        }
        evals = rules.evaluate(
            "research_gap", FinalGap(gap_type, facts, recency), {"current_year": current_year}
        )
        finals.append((gap, gap_type, reason, facts, recency, evals))

    async with db.system_transaction(actor_type="agent", actor_id=gap_agent.AGENT) as s:
        version = (
            int(
                await s.scalar(
                    select(func.coalesce(func.max(GapSet.version), 0)).where(
                        GapSet.project_id == ref.project_id
                    )
                )
                or 0
            )
            + 1
        )
        gap_set = GapSet(
            project_id=ref.project_id,
            owner_id=ref.owner_id,
            run_id=ref.run_id,
            synthesis_id=synthesis.id,
            version=version,
            revision_feedback=feedback,
            content={
                "summary": result.draft.summary,
                "actions": result.actions,
                "repairs": result.repairs,
                "evidence_count": len(evidence),
            },
            rules_passed=not any(e.blocking for e in result.evaluations)
            and not any(e.blocking for f in finals for e in f[5]),
            model=answered_by(used, llm.model),
        )
        s.add(gap_set)
        await s.flush()
        await store.save_evaluations(
            s,
            ref,
            stage_execution_id=stage_id,
            target_type="gap_set",
            target_id=gap_set.id,
            evaluations=result.evaluations,
        )
        for pos, (gap, g_type, reason, _facts, recency, evals) in enumerate(finals, start=1):
            check = checks[pos - 1]
            row = ResearchGap(
                gap_set_id=gap_set.id,
                project_id=ref.project_id,
                owner_id=ref.owner_id,
                position=pos,
                title=gap.title,
                description=gap.description,
                rationale=gap.rationale,
                gap_type=g_type,
                proposed_type=result.proposed[pos - 1],
                type_reason=reason,
                sub_question_ids=gap.sub_question_ids,
                recency=recency,
                novelty_search=check.to_dict(),
                addressed_by=len(check.addressing),
            )
            s.add(row)
            await s.flush()
            linked: set[str] = set()
            for role, labels in (("supports", gap.supporting), ("counter", gap.counter)):
                for label in labels:
                    ev = by_label.get(label)
                    if ev is None or ev.evidence_id in linked:
                        continue
                    linked.add(ev.evidence_id)
                    s.add(
                        GapEvidence(
                            gap_id=row.id,
                            evidence_id=uuid.UUID(ev.evidence_id),
                            owner_id=ref.owner_id,
                            role=role,
                        )
                    )
            await store.save_evaluations(
                s,
                ref,
                stage_execution_id=stage_id,
                target_type="research_gap",
                target_id=row.id,
                evaluations=evals,
            )
    return gap_set
