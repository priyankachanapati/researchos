"""Phase 5 on real Postgres: gap identification, search-bounded checks, rule-assigned taxonomy,
the gap-selection gate (select / revise / reject), resuming from a synthesis, privacy."""

import uuid
from typing import Any

import pytest
from sqlalchemy import select

from app.core.auth import AuthenticatedUser
from app.db.models import (
    AgentEvent,
    Approval,
    ApprovalStatus,
    GapEvidence,
    GapSet,
    LiteratureSearch,
    Project,
    ResearchGap,
    RuleEvaluationRow,
    WorkflowRun,
)
from app.db.session import Database
from app.llm.client import LLMCallError
from app.orchestration.service import WorkflowError, decide, start_run
from app.symbolic.engine import default_engine

from ..conftest import new_user_id
from .conftest import OPTS, FakeLLM, drain, fake_toolkit, select_first_gap, valid_plan

pytestmark = pytest.mark.db
RULES = default_engine()


async def _to_gap_gate(
    database: Database,
    make_runner: Any,
    user: AuthenticatedUser,
    project_id: uuid.UUID,
    llm: FakeLLM,
    toolkit: Any = None,
) -> tuple[uuid.UUID, Any]:
    run = await start_run(database, user, project_id, OPTS)
    runner_cm = make_runner(llm, toolkit)
    runner = await runner_cm.__aenter__()
    await drain(runner, run.id)
    async with database.user_transaction(user) as s:
        approval = await s.scalar(select(Approval).where(Approval.run_id == run.id, Approval.gate == "plan"))
    assert approval is not None
    await decide(database, user, RULES, approval.id, decision="approve", feedback=None, edited_plan=None)
    await drain(runner, run.id)
    return run.id, (runner_cm, runner)


async def _gaps(
    database: Database, user: AuthenticatedUser, run_id: uuid.UUID
) -> tuple[list[GapSet], list[ResearchGap]]:
    async with database.user_transaction(user) as s:
        sets = (await s.scalars(select(GapSet).where(GapSet.run_id == run_id).order_by(GapSet.version))).all()
        gaps = (
            (
                await s.scalars(
                    select(ResearchGap)
                    .where(ResearchGap.gap_set_id == sets[-1].id)
                    .order_by(ResearchGap.position)
                )
            ).all()
            if sets
            else []
        )
    return list(sets), list(gaps)


async def test_gap_identification_end_to_end(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    llm = FakeLLM([valid_plan()])
    run_id, (cm, runner) = await _to_gap_gate(database, make_runner, user, project_id, llm)
    try:
        async with database.user_transaction(user) as s:
            run = await s.get(WorkflowRun, run_id)
            pending = await s.scalar(
                select(Approval).where(Approval.run_id == run_id, Approval.gate == "gap")
            )
        assert run is not None and run.status == "waiting_approval" and run.current_stage == "gaps"
        assert (
            pending is not None
            and pending.status == ApprovalStatus.pending
            and pending.target_type == "gap_set"
        )

        sets, gaps = await _gaps(database, user, run_id)
        assert len(sets) == 1 and sets[0].status == "pending_selection" and sets[0].rules_passed
        # the uncited gap was dropped; novelty wording removed after repair rounds
        assert [g.title for g in gaps][:2] == ["Fusion on small API corpora", "Latency cost of fusion"]
        assert len(gaps) == 3 and "novel" not in gaps[2].title.lower()
        assert "never been studied" not in gaps[2].description
        assert "novel" not in sets[0].content["summary"].lower()
        actions = {a["action"] for a in sets[0].content["actions"]}
        assert {"removed_uncited_gap", "removed_novelty_claim"} <= actions
        assert (
            llm.calls.count("GapSetDraft") == 3 and sets[0].content["repairs"] == [["GAP-001", "GAP-005"]] * 2
        )

        # taxonomy assigned by rules, not by the model
        by_title = {g.title: g for g in gaps}
        small = by_title["Fusion on small API corpora"]
        assert small.gap_type == "author_reported" and "verified quote" in small.type_reason
        latency = by_title["Latency cost of fusion"]
        assert latency.proposed_type == "candidate" and latency.gap_type == "no_prior_work_found"
        assert "not a claim of novelty" in latency.type_reason
        assert latency.novelty_search["sources_ok"] == ["arxiv", "openalex", "semantic_scholar"]
        assert latency.novelty_search["searched_at"] and latency.addressed_by == 0
        assert gaps[2].gap_type == "inferred"
        assert all(g.recency.get("latest_supporting_year") for g in gaps)

        async with database.user_transaction(user) as s:
            links = (
                await s.scalars(select(GapEvidence).where(GapEvidence.gap_id.in_([g.id for g in gaps])))
            ).all()
            checks = (
                await s.scalars(
                    select(LiteratureSearch).where(
                        LiteratureSearch.run_id == run_id, LiteratureSearch.purpose == "gap_check"
                    )
                )
            ).all()
            evals = (
                await s.scalars(select(RuleEvaluationRow).where(RuleEvaluationRow.run_id == run_id))
            ).all()
            events = [
                e.type
                for e in (
                    await s.scalars(
                        select(AgentEvent).where(AgentEvent.run_id == run_id).order_by(AgentEvent.id)
                    )
                ).all()
            ]
        assert links and all(link.role == "supports" for link in links)
        assert len(checks) == 3 * 3  # one targeted query per gap x three databases, all logged
        per_gap = [e for e in evals if e.target_type == "research_gap"]
        assert len(per_gap) == 3 * 4 and not any(e.passed is False and e.severity == "error" for e in per_gap)
        assert {e.rule_id for e in evals if e.target_type == "gap_set"} == {"GAP-001", "GAP-005", "GAP-007"}
        assert events.count("gaps.search_checked") == 3 and events[-2:] == [
            "gaps.created",
            "approval.requested",
        ]

        chosen = await select_first_gap(database, user, run_id)
        await drain(runner, run_id)
    finally:
        await cm.__aexit__(None, None, None)
    sets, _ = await _gaps(database, user, run_id)
    async with database.user_transaction(user) as s:
        run = await s.get(WorkflowRun, run_id)
        project = await s.get(Project, project_id)
    assert sets[0].status == "selected" and sets[0].selected_gap_id == chosen
    assert run is not None and run.status == "waiting_approval" and run.completed_through == "gaps"
    assert project is not None and project.current_stage == "experiment_design"  # next: design gate


async def test_search_finding_addressing_work_blocks_strong_labels(
    database: Database, make_runner, user_project
) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    llm = FakeLLM([valid_plan()])
    run_id, (cm, _runner) = await _to_gap_gate(
        database, make_runner, user, project_id, llm, fake_toolkit(addressing=True)
    )
    await cm.__aexit__(None, None, None)
    _, gaps = await _gaps(database, user, run_id)
    latency = next(g for g in gaps if g.title == "Latency cost of fusion")
    assert latency.addressed_by == 1 and latency.gap_type in ("author_reported", "inferred")
    hit = next(r for r in latency.novelty_search["results"] if r["relation"] == "addresses")
    assert hit["title"].startswith("Addressing work") and hit["source"] == "openalex"
    assert "address it" in latency.type_reason
    assert llm.calls.count("AddressingJudgement") == 1  # only the gap whose search returned unseen work


async def test_partly_related_work_limits_the_label_to_candidate(
    database: Database, make_runner, user_project
) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    run_id, (cm, _runner) = await _to_gap_gate(
        database, make_runner, user, project_id, FakeLLM([valid_plan()]), fake_toolkit(partial=True)
    )
    await cm.__aexit__(None, None, None)
    _, gaps = await _gaps(database, user, run_id)
    latency = next(g for g in gaps if g.title == "Latency cost of fusion")
    assert latency.gap_type == "candidate" and latency.addressed_by == 0
    assert "prior work exists nearby" in latency.type_reason
    assert [r["relation"] for r in latency.novelty_search["results"]] == ["partially"]


async def test_judgement_unavailable_means_no_search_bounded_label(
    database: Database, make_runner, user_project
) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    llm = FakeLLM([valid_plan()], judge_error=LLMCallError("All model providers failed", retryable=True))
    run_id, (cm, _runner) = await _to_gap_gate(
        database, make_runner, user, project_id, llm, fake_toolkit(addressing=True)
    )
    await cm.__aexit__(None, None, None)
    _, gaps = await _gaps(database, user, run_id)
    latency = next(g for g in gaps if g.title == "Latency cost of fusion")
    assert latency.novelty_search["judged"] is False
    assert latency.gap_type in ("author_reported", "inferred") and latency.gap_type != "no_prior_work_found"


async def test_revise_then_reject_gaps(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    llm = FakeLLM([valid_plan()])
    run_id, (cm, runner) = await _to_gap_gate(database, make_runner, user, project_id, llm)
    try:
        async with database.user_transaction(user) as s:
            first = await s.scalar(select(Approval).where(Approval.run_id == run_id, Approval.gate == "gap"))
        assert first is not None
        with pytest.raises(WorkflowError) as exc:  # a revision needs feedback
            await decide(
                database, user, RULES, first.id, decision="request_revision", feedback=None, edited_plan=None
            )
        assert exc.value.status_code == 422
        await decide(
            database,
            user,
            RULES,
            first.id,
            decision="request_revision",
            feedback="Focus on latency at scale.",
            edited_plan=None,
        )
        await drain(runner, run_id)
        sets, gaps = await _gaps(database, user, run_id)
        assert [x.status for x in sets] == ["superseded", "pending_selection"]
        assert sets[1].revision_feedback == "Focus on latency at scale." and gaps[0].title.endswith(
            "(revised)"
        )
        async with database.user_transaction(user) as s:
            second = await s.scalar(
                select(Approval).where(
                    Approval.run_id == run_id, Approval.gate == "gap", Approval.status == "pending"
                )
            )
        assert second is not None and second.target_id == sets[1].id
        await decide(
            database, user, RULES, second.id, decision="reject", feedback="Not useful", edited_plan=None
        )
        await drain(runner, run_id)
    finally:
        await cm.__aexit__(None, None, None)
    sets, _ = await _gaps(database, user, run_id)
    async with database.user_transaction(user) as s:
        run = await s.get(WorkflowRun, run_id)
        project = await s.get(Project, project_id)
    assert sets[1].status == "rejected"
    assert run is not None and run.status == "cancelled" and run.error == "Gaps rejected by researcher"
    assert project is not None and project.current_stage == "synthesis"  # earlier work stays


async def test_start_from_synthesis_and_privacy(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    with pytest.raises(WorkflowError):
        await start_run(database, user, project_id, OPTS, "gaps")  # nothing approved yet
    run_id, (cm, runner) = await _to_gap_gate(
        database, make_runner, user, project_id, FakeLLM([valid_plan()])
    )
    await select_first_gap(database, user, run_id)
    await drain(runner, run_id)
    await cm.__aexit__(None, None, None)

    from app.orchestration.service import cancel_run

    await cancel_run(database, user, run_id)  # leave the pending design gate
    llm = FakeLLM([valid_plan()])
    auto = await start_run(database, user, project_id, OPTS)  # auto → design (a gap is selected)
    assert auto.config["start_from"] == "design" and auto.config["selected_gap_id"]
    await cancel_run(database, user, auto.id)
    run = await start_run(database, user, project_id, OPTS, "gaps")  # explicit redo of gaps
    assert run.config["start_from"] == "gaps" and run.config["synthesis_id"]
    async with make_runner(llm) as runner2:
        await drain(runner2, run.id)
    assert "ResearchPlanDraft" not in llm.calls and "PaperAnalysisDraft" not in llm.calls
    sets, _ = await _gaps(database, user, run.id)
    assert sets and sets[0].version == 2 and sets[0].status == "pending_selection"

    stranger = AuthenticatedUser(user_id=new_user_id(), role="researcher", email=None)
    async with database.user_transaction(stranger) as s:
        assert (await s.scalars(select(GapSet))).all() == []
        assert (await s.scalars(select(ResearchGap))).all() == []
        assert (await s.scalars(select(GapEvidence))).all() == []
