"""Phase 4 end to end on real Postgres: search → verify → full text → analysis → evidence →
synthesis, plus resume-from-approved-plan, failure modes, the HTTP API and privacy."""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from sqlalchemy import select, text

from app.core.auth import AuthenticatedUser, ClerkJWTVerifier
from app.db.models import (
    AgentEvent,
    Approval,
    Claim,
    ClaimEvidence,
    EvidenceItem,
    LiteratureSearch,
    Paper,
    PaperAnalysis,
    ProjectPaper,
    RuleEvaluationRow,
    Synthesis,
    WorkflowRun,
)
from app.db.session import Database
from app.llm.client import LLMCallError
from app.main import create_app
from app.orchestration.service import WorkflowError, decide, start_run
from app.rag.service import KnowledgeService
from app.symbolic.engine import default_engine

from ..conftest import ISSUER, ORIGIN, TokenFactory, new_user_id
from .conftest import (
    OPTS,
    FakeLLM,
    HashEmbedder,
    drain,
    fake_papers,
    fake_toolkit,
    finish_experiment,
    make_user_project,
    select_first_gap,
    valid_plan,
)

pytestmark = pytest.mark.db
RULES = default_engine()


async def _approved_run(
    database: Database,
    make_runner: Any,
    user: AuthenticatedUser,
    project_id: uuid.UUID,
    llm: FakeLLM,
    toolkit: Any = None,
) -> uuid.UUID:
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(llm, toolkit) as runner:
        await drain(runner, run.id)
        async with database.user_transaction(user) as s:
            approval = await s.scalar(select(Approval).where(Approval.run_id == run.id))
        assert approval is not None
        await decide(database, user, RULES, approval.id, decision="approve", feedback=None, edited_plan=None)
        await drain(runner, run.id)
        async with database.user_transaction(user) as s:
            r = await s.get(WorkflowRun, run.id)
        if r is not None and r.status == "waiting_approval":  # gap selection, then design and code gates
            await select_first_gap(database, user, run.id)
            await drain(runner, run.id)
            await finish_experiment(database, user, runner, run.id)
    return run.id


async def test_literature_and_synthesis_end_to_end(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    llm = FakeLLM([valid_plan()])
    toolkit = fake_toolkit()
    run_id = await _approved_run(database, make_runner, user, project_id, llm, toolkit)

    async with database.user_transaction(user) as s:
        run = await s.get(WorkflowRun, run_id)
        assert run is not None and run.status == "completed" and run.completed_through == "report"
        rows = (
            await s.execute(
                select(ProjectPaper, Paper)
                .join(Paper, Paper.id == ProjectPaper.paper_id)
                .where(ProjectPaper.run_id == run_id)
                .order_by(ProjectPaper.rank)
            )
        ).all()
        searches = (
            await s.scalars(
                select(LiteratureSearch).where(
                    LiteratureSearch.run_id == run_id, LiteratureSearch.purpose == "review"
                )
            )
        ).all()
        analyses = (await s.scalars(select(PaperAnalysis).where(PaperAnalysis.run_id == run_id))).all()
        evidence = (await s.scalars(select(EvidenceItem).where(EvidenceItem.run_id == run_id))).all()
        syn = await s.scalar(select(Synthesis).where(Synthesis.run_id == run_id))
        assert syn is not None
        claims = (
            await s.scalars(select(Claim).where(Claim.synthesis_id == syn.id).order_by(Claim.position))
        ).all()
        links = (
            await s.scalars(select(ClaimEvidence).where(ClaimEvidence.claim_id.in_([c.id for c in claims])))
        ).all()
        evals = (await s.scalars(select(RuleEvaluationRow).where(RuleEvaluationRow.run_id == run_id))).all()
        events = [
            e.type
            for e in (
                await s.scalars(select(AgentEvent).where(AgentEvent.run_id == run_id).order_by(AgentEvent.id))
            ).all()
        ]
        chunk_text = (
            await s.execute(text("select string_agg(content, ' ') from public.paper_chunks"))
        ).scalar()

    # every query was sent to every database, and each request is logged
    assert len(searches) == 3 * 3 and {x.source for x in searches} == {
        "arxiv",
        "semantic_scholar",
        "openalex",
    }
    assert sum(t.calls.count("PaperAnalysisDraft") for t in [llm]) == 4
    included = [(pp, p) for pp, p in rows if pp.included]
    excluded = [(pp, p) for pp, p in rows if not pp.included]
    assert len(included) == 4 and all(p.metadata_verified for _, p in included)
    assert [p.title for _, p in excluded] == ["Fabricated survey of RAG faithfulness"]
    assert "metadata not verified" in excluded[0][0].inclusion_reason
    # full text only where an open-access PDF could be fetched (arXiv); others fall back to abstracts
    status = {p.title: p.fulltext_status for _, p in included}
    assert status["Hybrid retrieval for faithful RAG"] == "full_text"
    assert status["Reciprocal rank fusion in RAG pipelines"] == "abstract_only"  # PDF host returned 403
    assert chunk_text is not None and "Condorcet" not in chunk_text  # references are not indexed

    # analyses: quotes verified against the stored text; the paraphrase is caught
    assert all(a.status == "ok" for a in analyses) and len(analyses) == 4
    assert {a.model for a in analyses} == {"fake/fake-model"}  # the model that actually answered
    full = next(a for a in analyses if a.based_on == "full_text")
    assert full.limitations and full.limitations[0]["stated_by_authors"] and full.limitations[0]["verified"]
    quotes = [e for e in evidence if e.kind != "passage"]
    assert any(not e.verified for e in quotes) and all(e.verified for e in evidence if e.kind == "passage")
    assert all(
        e.page
        for e in quotes
        if e.verified and e.chunk_id and e.paper_id == full.paper_id and e.kind == "limitation_quote"
    )

    # rules: LIT-003 flags the paraphrase, LIT-005 flags abstract-only coverage, nothing blocks
    lit = {e.rule_id: e.passed for e in evals if e.target_type == "literature_review"}
    assert lit == {"LIT-001": True, "LIT-002": True, "LIT-003": False, "LIT-004": True, "LIT-005": False}

    # synthesis: repair rounds, then deterministic fixes recorded; every claim cites verified evidence
    assert llm.calls.count("SynthesisDraft") == 3  # draft + 2 repairs (the fake never fixes itself)
    actions = {a["action"] for a in syn.content["actions"]}
    assert {"reclassified", "removed_uncited_claim"} <= actions
    assert [(c.claim_type, c.proposed_type) for c in claims] == [
        ("consensus", "consensus"),
        ("finding", "consensus"),
    ]
    assert links and all(link.stance == "supports" for link in links)
    linked = {e.id: e for e in evidence}
    assert all(linked[link.evidence_id].verified for link in links)
    syn_rules = {e.rule_id: e.passed for e in evals if e.target_type == "synthesis"}
    assert syn_rules["SYN-001"] and syn_rules["SYN-002"] and syn_rules["SYN-003"] and syn.rules_passed
    assert events.index("synthesis.created") < events.index("gaps.created") and events[-1] == "run.completed"
    assert "literature.papers_selected" in events and events.count("literature.paper_analysed") == 4


async def test_continue_from_approved_plan_and_guard(database: Database, make_runner) -> None:  # type: ignore[no-untyped-def]
    user, project_id = await make_user_project(database)
    with pytest.raises(WorkflowError) as exc:
        await start_run(database, user, project_id, OPTS, "literature")
    assert exc.value.status_code == 409

    first = await _approved_run(database, make_runner, user, project_id, FakeLLM([valid_plan()]))
    llm = FakeLLM([valid_plan()])
    auto = await start_run(database, user, project_id, OPTS)  # auto → furthest stage: analysis
    assert auto.config["start_from"] == "report" and auto.config["analysis_id"]
    from app.orchestration.service import cancel_run

    await cancel_run(database, user, auto.id)
    run = await start_run(database, user, project_id, OPTS, "literature")  # redo the review only
    assert run.config["start_from"] == "literature" and run.config["approved_plan_id"]
    async with make_runner(llm) as runner:
        await drain(runner, run.id)
        await select_first_gap(database, user, run.id)
        await drain(runner, run.id)
        await finish_experiment(database, user, runner, run.id)
    assert "ResearchPlanDraft" not in llm.calls  # no re-planning
    async with database.user_transaction(user) as s:
        r = await s.get(WorkflowRun, run.id)
        versions = (
            await s.scalars(select(Synthesis.version).where(Synthesis.project_id == project_id))
        ).all()
        stale = (await s.scalars(select(ProjectPaper).where(ProjectPaper.run_id == first))).all()
    assert r is not None and r.status == "completed" and sorted(versions) == [1, 2]
    assert stale == []  # same papers were re-found: rows now belong to the new run

    # explicit re-planning is still possible
    replan = await start_run(database, user, project_id, OPTS, "planning")
    assert replan.config["start_from"] == "planning"


async def test_too_few_verified_papers_stops_the_run(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    papers = [p for p in fake_papers() if not p.doi and not p.arxiv_id]  # only the unverifiable one
    run_id = await _approved_run(
        database, make_runner, user, project_id, FakeLLM([valid_plan()]), fake_toolkit(papers=papers)
    )
    async with database.user_transaction(user) as s:
        r = await s.get(WorkflowRun, run_id)
        events = [
            e.type
            for e in (
                await s.scalars(select(AgentEvent).where(AgentEvent.run_id == run_id).order_by(AgentEvent.id))
            ).all()
        ]
    assert r is not None and r.status == "failed" and "LIT-002" in (r.error or "")
    assert events[-2:] == ["run.failed", "controller.finding"] and "stage.failed" in events


async def test_source_outage_is_logged_not_fatal(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    toolkit = fake_toolkit(failing_sources=["semantic_scholar"])
    run_id = await _approved_run(database, make_runner, user, project_id, FakeLLM([valid_plan()]), toolkit)
    async with database.user_transaction(user) as s:
        r = await s.get(WorkflowRun, run_id)
        failed = (
            await s.scalars(
                select(LiteratureSearch).where(
                    LiteratureSearch.run_id == run_id,
                    LiteratureSearch.status == "error",
                    LiteratureSearch.purpose == "review",
                )
            )
        ).all()
    assert r is not None and r.status == "completed"
    assert len(failed) == 3 and all(
        f.source == "semantic_scholar" and "429" in (f.error or "") for f in failed
    )


async def test_analysis_failures_are_recorded_and_block(
    database: Database, make_runner, user_project
) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    llm = FakeLLM([valid_plan()], analysis_error=LLMCallError("All model providers failed", retryable=True))
    run_id = await _approved_run(database, make_runner, user, project_id, llm)
    async with database.user_transaction(user) as s:
        r = await s.get(WorkflowRun, run_id)
        analyses = (await s.scalars(select(PaperAnalysis).where(PaperAnalysis.run_id == run_id))).all()
    # each paper: first try + one retry (toolkit retry waits = (0,)), then recorded as failed
    assert llm.calls.count("PaperAnalysisDraft") == 4 * 2
    assert len(analyses) == 4 and all(a.status == "failed" for a in analyses)
    assert r is not None and r.status == "failed" and "LIT-002" in (r.error or "")


# ----------------------------------------------------------------------------- HTTP API


class _NoReranker:
    def score(self, query: str, passages: Any) -> list[float]:
        return [0.0 for _ in passages]


@pytest.fixture
async def api(verifier: ClerkJWTVerifier, database: Database) -> AsyncIterator[httpx.AsyncClient]:
    from app.core.config import Settings

    settings = Settings(
        _env_file=None,  # hermetic: never read the developer's backend/.env
        environment="test",
        database_url="postgresql+psycopg://unused@localhost/none",  # type: ignore[arg-type]
        clerk_issuer=ISSUER,
        clerk_authorized_parties=[ORIGIN],
        cors_origins=[ORIGIN],
        groq_api_key="test-key",  # type: ignore[arg-type]
    )
    kb = KnowledgeService(embedder=HashEmbedder(), reranker=_NoReranker(), generator=None)
    app = create_app(settings, verifier=verifier, database=database, knowledge=kb)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


async def test_literature_api_and_privacy(
    api: httpx.AsyncClient, database: Database, make_runner, make_token: TokenFactory
) -> None:  # type: ignore[no-untyped-def]
    uid = new_user_id()
    owner = {"Authorization": f"Bearer {make_token(uid)}"}
    other = {"Authorization": f"Bearer {make_token(new_user_id())}"}
    pid = (
        await api.post(
            "/v1/projects",
            json={
                "title": "Hybrid RAG",
                "research_question": "Does hybrid retrieval improve RAG answer faithfulness?",
            },
            headers=owner,
        )
    ).json()["id"]
    assert (await api.get(f"/v1/projects/{pid}/literature", headers=owner)).json()["papers"] == []

    run = (await api.post(f"/v1/projects/{pid}/runs", headers=owner)).json()
    async with make_runner(FakeLLM([valid_plan()])) as runner:
        await drain(runner, uuid.UUID(run["id"]))
        approval = (await api.get("/v1/approvals", headers=owner)).json()[0]
        assert (
            await api.post(
                f"/v1/approvals/{approval['id']}/decision", json={"decision": "approve"}, headers=owner
            )
        ).status_code == 200
        await drain(runner, uuid.UUID(run["id"]))

    review = (await api.get(f"/v1/projects/{pid}/literature", headers=owner)).json()
    assert review["run_id"] == run["id"] and len(review["searches"]) == 9
    included = [p for p in review["papers"] if p["included"]]
    assert len(included) == 4 and all(p["analysis"] and p["paper"]["metadata_verified"] for p in included)
    assert {e["rule_id"] for e in review["evaluations"]} == {
        "LIT-001",
        "LIT-002",
        "LIT-003",
        "LIT-004",
        "LIT-005",
    }
    assert all(e["title"] for e in review["evaluations"])
    paper_id = included[0]["paper"]["id"]
    assert (await api.get(f"/v1/projects/{pid}/papers/{paper_id}/abstract", headers=owner)).json()["abstract"]

    syntheses = (await api.get(f"/v1/projects/{pid}/syntheses", headers=owner)).json()
    detail = (await api.get(f"/v1/syntheses/{syntheses[0]['id']}", headers=owner)).json()
    assert detail["claims"] and all(c["evidence"] for c in detail["claims"])
    ev = detail["claims"][0]["evidence"][0]
    assert ev["verified"] and ev["quote"] and ev["paper_ref"].endswith(")") and ev["url"]
    assert (
        detail["claims"][1]["proposed_type"] == "consensus" and detail["claims"][1]["claim_type"] == "finding"
    )

    hits = (
        await api.post(
            f"/v1/projects/{pid}/evidence/search",
            json={"query": "faithfulness of hybrid retrieval"},
            headers=owner,
        )
    ).json()
    assert hits and all(h["paper_title"] for h in hits)
    bad = await api.post(f"/v1/projects/{pid}/evidence/search", json={"query": "x"}, headers=owner)
    assert bad.status_code == 422

    # another user sees nothing: 404 on the project's resources, and RLS hides cached papers
    for path in (
        f"/v1/projects/{pid}/literature",
        f"/v1/projects/{pid}/syntheses",
        f"/v1/syntheses/{syntheses[0]['id']}",
        f"/v1/projects/{pid}/papers/{paper_id}/abstract",
    ):
        assert (await api.get(path, headers=other)).status_code == 404, path
    assert (
        await api.post(
            f"/v1/projects/{pid}/evidence/search", json={"query": "hybrid retrieval"}, headers=other
        )
    ).status_code == 404
    stranger = AuthenticatedUser(user_id=new_user_id(), role="researcher", email=None)
    async with database.user_transaction(stranger) as s:
        assert (await s.scalars(select(Paper))).all() == []
        assert (await s.execute(text("select count(*) from public.paper_chunks"))).scalar() == 0
        assert (await s.scalars(select(EvidenceItem))).all() == []
