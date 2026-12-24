"""Literature review (Corpus B) and synthesis endpoints. All reads go through RLS."""

import uuid
from typing import Any

from anyio import to_thread
from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import select, text

from app.api.deps import DB, CurrentUser, ExpensiveUser
from app.db import repositories as repo
from app.db.models import (
    Approval,
    Claim,
    ClaimEvidence,
    EvidenceItem,
    GapEvidence,
    GapSet,
    LiteratureSearch,
    Paper,
    PaperAnalysis,
    ProjectPaper,
    ResearchGap,
    RuleEvaluationRow,
    StageExecution,
    Synthesis,
)
from app.orchestration.literature_stage import paper_ref
from app.rag.models import vector_literal
from app.schemas.literature import (
    AbstractOut,
    AnalysisOut,
    ClaimEvidenceOut,
    ClaimOut,
    EvidencePassage,
    EvidenceSearchIn,
    GapEvidenceOut,
    GapOut,
    GapSetDetail,
    GapSetOut,
    LiteratureReview,
    PaperOut,
    ProjectPaperOut,
    SearchLogOut,
    SynthesisDetail,
    SynthesisOut,
)
from app.schemas.workflow import ApprovalOut, RuleEvaluationOut
from app.symbolic.engine import RuleEngine

router = APIRouter(tags=["literature"])


def _titles(request: Request) -> dict[str, str]:
    engine: RuleEngine = request.app.state.rules
    return {r.id: r.title for r in engine.rules}


def _paper_url(p: Paper) -> str | None:
    if p.doi:
        return f"https://doi.org/{p.doi}"
    if p.arxiv_id:
        return f"https://arxiv.org/abs/{p.arxiv_id}"
    return p.url


async def _require_project(s: Any, user: Any, project_id: uuid.UUID) -> None:
    if await repo.get_project(s, user, project_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")


@router.get("/projects/{project_id}/literature", response_model=LiteratureReview)
async def literature_review(
    project_id: uuid.UUID, request: Request, user: CurrentUser, db: DB
) -> LiteratureReview:
    """The most recent literature review of the project: papers (included and excluded,
    with reasons), per-paper analyses, the search log and the LIT-* rule trace."""
    titles = _titles(request)
    async with db.user_transaction(user) as s:
        await _require_project(s, user, project_id)
        run_id = await s.scalar(
            select(LiteratureSearch.run_id)
            .where(LiteratureSearch.project_id == project_id, LiteratureSearch.purpose == "review")
            .order_by(LiteratureSearch.id.desc())
            .limit(1)
        )
        if run_id is None:
            return LiteratureReview(run_id=None, papers=[], searches=[], evaluations=[])
        rows = (
            await s.execute(
                select(ProjectPaper, Paper)
                .join(Paper, Paper.id == ProjectPaper.paper_id)
                .where(ProjectPaper.project_id == project_id, ProjectPaper.run_id == run_id)
                .order_by(ProjectPaper.included.desc(), ProjectPaper.rank)
            )
        ).all()
        analyses = {
            a.paper_id: a
            for a in (await s.scalars(select(PaperAnalysis).where(PaperAnalysis.run_id == run_id))).all()
        }
        searches = (
            await s.scalars(
                select(LiteratureSearch)
                .where(LiteratureSearch.run_id == run_id, LiteratureSearch.purpose == "review")
                .order_by(LiteratureSearch.id)
            )
        ).all()
        stage_ids = (
            await s.scalars(
                select(StageExecution.id).where(
                    StageExecution.run_id == run_id, StageExecution.stage == "literature"
                )
            )
        ).all()
        evals = (
            await s.scalars(
                select(RuleEvaluationRow)
                .where(
                    RuleEvaluationRow.target_type == "literature_review",
                    RuleEvaluationRow.target_id.in_(stage_ids),
                )
                .order_by(RuleEvaluationRow.id.desc())
            )
        ).all()
    latest: dict[str, RuleEvaluationRow] = {}
    for e in evals:  # newest evaluation per rule
        latest.setdefault(e.rule_id, e)
    return LiteratureReview(
        run_id=run_id,
        papers=[
            ProjectPaperOut(
                paper=PaperOut.model_validate(p),
                relevance=pp.relevance,
                rank=pp.rank,
                included=pp.included,
                inclusion_reason=pp.inclusion_reason,
                found_by=pp.found_by,
                analysis=AnalysisOut.model_validate(analyses[p.id]) if p.id in analyses else None,
            )
            for pp, p in rows
        ],
        searches=[SearchLogOut.model_validate(x) for x in searches],
        evaluations=[
            RuleEvaluationOut.model_validate(e).model_copy(update={"title": titles.get(e.rule_id)})
            for e in sorted(latest.values(), key=lambda e: e.rule_id)
        ],
    )


@router.get("/projects/{project_id}/papers/{paper_id}/abstract", response_model=AbstractOut)
async def paper_abstract(
    project_id: uuid.UUID, paper_id: uuid.UUID, user: CurrentUser, db: DB
) -> AbstractOut:
    async with db.user_transaction(user) as s:
        await _require_project(s, user, project_id)
        linked = await s.get(ProjectPaper, (project_id, paper_id))
        paper = await s.get(Paper, paper_id)
        if linked is None or paper is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Paper not found")
        return AbstractOut(abstract=paper.abstract)


@router.get("/projects/{project_id}/syntheses", response_model=list[SynthesisOut])
async def list_syntheses(project_id: uuid.UUID, user: CurrentUser, db: DB) -> list[SynthesisOut]:
    async with db.user_transaction(user) as s:
        await _require_project(s, user, project_id)
        rows = (
            await s.scalars(
                select(Synthesis).where(Synthesis.project_id == project_id).order_by(Synthesis.version.desc())
            )
        ).all()
    return [SynthesisOut.model_validate(r) for r in rows]


@router.get("/syntheses/{synthesis_id}", response_model=SynthesisDetail)
async def synthesis_detail(
    synthesis_id: uuid.UUID, request: Request, user: CurrentUser, db: DB
) -> SynthesisDetail:
    titles = _titles(request)
    async with db.user_transaction(user) as s:
        syn = await s.get(Synthesis, synthesis_id)
        if syn is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Synthesis not found")
        claims = (
            await s.scalars(select(Claim).where(Claim.synthesis_id == synthesis_id).order_by(Claim.position))
        ).all()
        links = (
            await s.execute(
                select(ClaimEvidence, EvidenceItem, Paper)
                .join(EvidenceItem, EvidenceItem.id == ClaimEvidence.evidence_id)
                .join(Paper, Paper.id == EvidenceItem.paper_id)
                .where(ClaimEvidence.claim_id.in_([c.id for c in claims]))
            )
        ).all()
        evals = (
            await s.scalars(
                select(RuleEvaluationRow)
                .where(
                    RuleEvaluationRow.target_type == "synthesis", RuleEvaluationRow.target_id == synthesis_id
                )
                .order_by(RuleEvaluationRow.rule_id)
            )
        ).all()
    by_claim: dict[uuid.UUID, list[ClaimEvidenceOut]] = {}
    for link, ev, paper in links:
        by_claim.setdefault(link.claim_id, []).append(
            ClaimEvidenceOut(
                id=ev.id,
                paper_id=paper.id,
                paper_title=paper.title,
                paper_ref=paper_ref(paper.authors, paper.year),
                kind=ev.kind,
                quote=ev.quote,
                page=ev.page,
                verified=ev.verified,
                url=_paper_url(paper),
                stance=link.stance,
            )
        )
    return SynthesisDetail(
        synthesis=SynthesisOut.model_validate(syn),
        claims=[
            ClaimOut(
                id=c.id,
                position=c.position,
                text=c.text,
                claim_type=c.claim_type,
                proposed_type=c.proposed_type,
                sub_question_ids=c.sub_question_ids,
                evidence=sorted(by_claim.get(c.id, []), key=lambda e: (e.stance != "supports", e.paper_ref)),
            )
            for c in claims
        ],
        evaluations=[
            RuleEvaluationOut.model_validate(e).model_copy(update={"title": titles.get(e.rule_id)})
            for e in evals
        ],
    )


@router.post("/projects/{project_id}/evidence/search", response_model=list[EvidencePassage])
async def evidence_search(
    project_id: uuid.UUID, body: EvidenceSearchIn, request: Request, user: ExpensiveUser, db: DB
) -> list[EvidencePassage]:
    """Hybrid search over this project's included papers only (Corpus B)."""
    embedder, _ = await request.app.state.kb.models()
    vec = await to_thread.run_sync(embedder.embed_query, body.query)
    async with db.user_transaction(user) as s:
        await _require_project(s, user, project_id)
        rows = (
            await s.execute(
                text(
                    "select h.chunk_id, h.semantic_similarity, h.keyword_rank, h.rrf_score, "
                    "       c.paper_id, c.section, "
                    "       c.page, c.content, p.title, p.authors, p.year, p.doi, p.arxiv_id, p.url "
                    "  from public.paper_hybrid_search(:proj, cast(:v as extensions.halfvec), :q, :n) h "
                    "  join public.paper_chunks c on c.id = h.chunk_id "
                    "  join public.papers p on p.id = c.paper_id "
                    " order by h.rrf_score desc"
                ),
                {"proj": project_id, "v": vector_literal(vec), "q": body.query, "n": body.top_k},
            )
        ).all()
    out = []
    for r in rows:
        url = (
            f"https://doi.org/{r.doi}"
            if r.doi
            else (f"https://arxiv.org/abs/{r.arxiv_id}" if r.arxiv_id else r.url)
        )
        out.append(
            EvidencePassage(
                chunk_id=r.chunk_id,
                paper_id=r.paper_id,
                paper_title=r.title,
                paper_ref=paper_ref(r.authors, r.year),
                section=r.section,
                page=r.page,
                content=r.content,
                url=url,
                semantic_similarity=None
                if r.semantic_similarity is None
                else round(float(r.semantic_similarity), 4),
                keyword_rank=r.keyword_rank,
                rrf_score=round(float(r.rrf_score), 6),
            )
        )
    return out


# ----------------------------------------------------------------------------- gaps (Phase 5)


@router.get("/projects/{project_id}/gap-sets", response_model=list[GapSetOut])
async def list_gap_sets(project_id: uuid.UUID, user: CurrentUser, db: DB) -> list[GapSetOut]:
    async with db.user_transaction(user) as s:
        await _require_project(s, user, project_id)
        rows = (
            await s.scalars(
                select(GapSet).where(GapSet.project_id == project_id).order_by(GapSet.version.desc())
            )
        ).all()
    return [GapSetOut.model_validate(r) for r in rows]


@router.get("/gap-sets/{gap_set_id}", response_model=GapSetDetail)
async def gap_set_detail(gap_set_id: uuid.UUID, request: Request, user: CurrentUser, db: DB) -> GapSetDetail:
    titles = _titles(request)
    async with db.user_transaction(user) as s:
        gap_set = await s.get(GapSet, gap_set_id)
        if gap_set is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Gap set not found")
        gaps = (
            await s.scalars(
                select(ResearchGap).where(ResearchGap.gap_set_id == gap_set_id).order_by(ResearchGap.position)
            )
        ).all()
        links = (
            await s.execute(
                select(GapEvidence, EvidenceItem, Paper)
                .join(EvidenceItem, EvidenceItem.id == GapEvidence.evidence_id)
                .join(Paper, Paper.id == EvidenceItem.paper_id)
                .where(GapEvidence.gap_id.in_([g.id for g in gaps]))
            )
        ).all()
        analyses = (
            await s.scalars(select(PaperAnalysis).where(PaperAnalysis.run_id == select_run(gap_set)))
        ).all()
        evals = (
            await s.scalars(
                select(RuleEvaluationRow)
                .where(RuleEvaluationRow.target_id.in_([gap_set_id, *[g.id for g in gaps]]))
                .order_by(RuleEvaluationRow.rule_id)
            )
        ).all()
        approval = await s.scalar(
            select(Approval)
            .where(Approval.target_id == gap_set_id)
            .order_by(Approval.created_at.desc())
            .limit(1)
        )
    author_stated = {
        lim.get("evidence_id")
        for a in analyses
        for lim in (a.limitations or [])
        if lim.get("stated_by_authors") and lim.get("verified")
    }

    def rule_out(e: RuleEvaluationRow) -> RuleEvaluationOut:
        return RuleEvaluationOut.model_validate(e).model_copy(update={"title": titles.get(e.rule_id)})

    by_gap: dict[uuid.UUID, list[GapEvidenceOut]] = {}
    for link, ev, paper in links:
        by_gap.setdefault(link.gap_id, []).append(
            GapEvidenceOut(
                id=ev.id,
                paper_id=paper.id,
                paper_title=paper.title,
                paper_ref=paper_ref(paper.authors, paper.year),
                kind=ev.kind,
                quote=ev.quote,
                page=ev.page,
                verified=ev.verified,
                url=_paper_url(paper),
                role=link.role,
                author_stated=str(ev.id) in author_stated,
            )
        )
    return GapSetDetail(
        gap_set=GapSetOut.model_validate(gap_set),
        gaps=[
            GapOut(
                id=g.id,
                position=g.position,
                title=g.title,
                description=g.description,
                rationale=g.rationale,
                gap_type=g.gap_type,
                proposed_type=g.proposed_type,
                type_reason=g.type_reason,
                sub_question_ids=g.sub_question_ids,
                recency=g.recency,
                novelty_search=g.novelty_search,
                addressed_by=g.addressed_by,
                evidence=sorted(by_gap.get(g.id, []), key=lambda e: (e.role != "supports", e.paper_ref)),
                evaluations=[rule_out(e) for e in evals if e.target_id == g.id],
            )
            for g in gaps
        ],
        evaluations=[rule_out(e) for e in evals if e.target_id == gap_set_id],
        approval=ApprovalOut.model_validate(approval) if approval else None,
    )


def select_run(gap_set: GapSet) -> Any:
    """Analyses of the literature run the gap set was built from."""
    return select(Synthesis.run_id).where(Synthesis.id == gap_set.synthesis_id).scalar_subquery()
