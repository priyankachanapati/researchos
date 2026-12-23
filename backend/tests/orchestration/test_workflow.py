"""End-to-end workflow tests: graph + checkpointer + job queue + HITL + rules (fake LLM)."""

import uuid

import psycopg
import pytest
from sqlalchemy import select, text, update

from app.core.auth import AuthenticatedUser
from app.db.models import (
    AgentEvent,
    Approval,
    ApprovalStatus,
    Job,
    LLMCall,
    Project,
    ResearchPlan,
    RuleEvaluationRow,
    StageExecution,
    WorkflowRun,
)
from app.db.session import Database
from app.llm.client import LLMCallError
from app.orchestration import jobs
from app.orchestration.service import WorkflowError, cancel_run, decide, start_run
from app.symbolic.engine import default_engine

from .conftest import (
    OPTS,
    FakeLLM,
    broken_plan,
    drain,
    finish_experiment,
    make_user_project,
    select_first_gap,
    valid_plan,
)

pytestmark = pytest.mark.db
RULES = default_engine()


async def _state(db: Database, user: AuthenticatedUser, run_id: uuid.UUID):  # type: ignore[no-untyped-def]
    async with db.user_transaction(user) as s:
        run = await s.get(WorkflowRun, run_id)
        plans = (
            await s.scalars(
                select(ResearchPlan).where(ResearchPlan.run_id == run_id).order_by(ResearchPlan.version)
            )
        ).all()
        approvals = (
            await s.scalars(select(Approval).where(Approval.run_id == run_id).order_by(Approval.created_at))
        ).all()
        events = [
            e.type
            for e in (
                await s.scalars(select(AgentEvent).where(AgentEvent.run_id == run_id).order_by(AgentEvent.id))
            ).all()
        ]
        project = await s.get(Project, run.project_id) if run else None
        return run, list(plans), list(approvals), events, project


async def test_full_approval_flow(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    llm = FakeLLM([valid_plan()])
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(llm) as runner:
        assert await drain(runner, run.id) == 1
        r, plans, approvals, events, project = await _state(database, user, run.id)
        assert r.status == "waiting_approval" and r.current_stage == "planning" and r.started_at
        assert [p.status for p in plans] == ["pending_approval"] and plans[0].rules_passed
        assert approvals[0].status == ApprovalStatus.pending and approvals[0].summary["objectives"] == 2
        assert events == [
            "run.queued",
            "run.started",
            "stage.started",
            "llm.call",
            "plan.created",
            "approval.requested",
        ]
        assert project.status == "active"

        async with database.user_transaction(user) as s:
            calls = (await s.scalars(select(LLMCall).where(LLMCall.run_id == run.id))).all()
            evals = (
                await s.scalars(select(RuleEvaluationRow).where(RuleEvaluationRow.target_id == plans[0].id))
            ).all()
        assert [(c.agent, c.status, c.input_tokens, c.output_tokens) for c in calls] == [
            ("planning-agent", "ok", 900, 450)
        ]
        assert len(evals) == 8 and all(e.passed for e in evals)

        await decide(
            database, user, RULES, approvals[0].id, decision="approve", feedback=None, edited_plan=None
        )
        assert await drain(runner, run.id) == 1
        r, plans, approvals, events, project = await _state(database, user, run.id)
        # the run continues through literature and synthesis, then waits for gap selection
        assert (
            r.status == "waiting_approval"
            and r.current_stage == "gaps"
            and r.completed_through == "synthesis"
        )
        assert plans[0].status == "approved" and approvals[0].status == ApprovalStatus.approved
        assert events[events.index("approval.decided") + 1] == "plan.approved"
        assert events[-2:] == ["gaps.created", "approval.requested"]
        await select_first_gap(database, user, run.id)
        assert await drain(runner, run.id) == 1
        r, _, approvals, events, _ = await _state(database, user, run.id)
        assert r.status == "waiting_approval" and r.current_stage == "experiment_design"
        assert r.completed_through == "gaps" and events[-2:] == ["design.created", "approval.requested"]
        await finish_experiment(database, user, runner, run.id)
        r, _, approvals, events, project = await _state(database, user, run.id)
        assert r.status == "completed" and r.completed_through == "report" and r.finished_at
        assert [a.gate for a in approvals] == ["plan", "gap", "design", "code", "report"]
        assert all(a.status == ApprovalStatus.approved for a in approvals)
        assert [e for e in events if e != "llm.call"][-6:] == [
            "analysis.created",
            "stage.started",
            "report.created",
            "approval.requested",
            "approval.decided",
            "run.completed",
        ]
        assert project.status == "completed" and project.current_stage == "report"


async def test_symbolic_repair_loop(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    llm = FakeLLM([broken_plan(), valid_plan()])
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(llm) as runner:
        await drain(runner, run.id)
    r, plans, _, events, _ = await _state(database, user, run.id)
    assert len(llm.prompts) == 2
    assert "<rule_violations>" in llm.prompts[1] and "PLAN-003" in llm.prompts[1]
    assert "rules.repair" in events and plans[0].rules_passed
    assert r.status == "waiting_approval"


async def test_revision_then_approval(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    revised = valid_plan()
    revised["title"] = "Revised plan"
    llm = FakeLLM([valid_plan(), revised])
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(llm) as runner:
        await drain(runner, run.id)
        _, plans, approvals, _, _ = await _state(database, user, run.id)
        with pytest.raises(WorkflowError) as exc:  # feedback is mandatory for a revision
            await decide(
                database,
                user,
                RULES,
                approvals[0].id,
                decision="request_revision",
                feedback="  ",
                edited_plan=None,
            )
        assert exc.value.status_code == 422
        await decide(database, user, RULES, approvals[0].id, decision="request_revision",
                     feedback="Add a robustness objective", edited_plan=None)  # fmt: skip
        await drain(runner, run.id)
        r, plans, approvals, _events, _ = await _state(database, user, run.id)
        assert [(p.version, p.status) for p in plans] == [(1, "superseded"), (2, "pending_approval")]
        assert plans[1].based_on == plans[0].id and plans[1].revision_feedback == "Add a robustness objective"
        assert "Add a robustness objective" in llm.prompts[1] and "<previous_plan>" in llm.prompts[1]
        assert [a.status for a in approvals] == [ApprovalStatus.revision_requested, ApprovalStatus.pending]
        assert r.status == "waiting_approval"

        await decide(
            database, user, RULES, approvals[1].id, decision="approve", feedback=None, edited_plan=None
        )
        await drain(runner, run.id)
    r, plans, _, _, _ = await _state(database, user, run.id)
    assert r.status == "waiting_approval" and [p.status for p in plans] == ["superseded", "approved"]
    async with database.user_transaction(user) as s:
        stages = (
            await s.scalars(
                select(StageExecution)
                .where(StageExecution.run_id == run.id, StageExecution.stage == "planning")
                .order_by(StageExecution.attempt)
            )
        ).all()
    assert [(st.attempt, st.status) for st in stages] == [(1, "superseded"), (2, "succeeded")]


async def test_reject_closes_run(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(FakeLLM([valid_plan()])) as runner:
        await drain(runner, run.id)
        _, _, approvals, _, _ = await _state(database, user, run.id)
        await decide(
            database,
            user,
            RULES,
            approvals[0].id,
            decision="reject",
            feedback="Wrong direction",
            edited_plan=None,
        )
        await drain(runner, run.id)
    r, plans, approvals, events, project = await _state(database, user, run.id)
    assert r.status == "cancelled" and plans[0].status == "rejected" and events[-1] == "run.closed"
    assert approvals[0].feedback == "Wrong direction" and project.status == "paused"
    with pytest.raises(WorkflowError) as exc:  # decisions are final
        await decide(
            database, user, RULES, approvals[0].id, decision="approve", feedback=None, edited_plan=None
        )
    assert exc.value.status_code == 409


async def test_noncompliant_plan_cannot_be_approved(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(FakeLLM([broken_plan()])) as runner:  # stays broken after both repairs
        await drain(runner, run.id)
    _, plans, approvals, _, _ = await _state(database, user, run.id)
    assert plans[0].rules_passed is False and approvals[0].summary["failing_rules"] == ["PLAN-003"]
    with pytest.raises(WorkflowError) as exc:
        await decide(
            database, user, RULES, approvals[0].id, decision="approve", feedback=None, edited_plan=None
        )
    assert exc.value.status_code == 422 and exc.value.details["rule"] == "APPROVAL-001"
    await decide(
        database,
        user,
        RULES,
        approvals[0].id,
        decision="request_revision",
        feedback="Add all stages",
        edited_plan=None,
    )


async def test_edit_then_approve(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(FakeLLM([valid_plan()])) as runner:
        await drain(runner, run.id)
        _, _, approvals, _, _ = await _state(database, user, run.id)
        bad = valid_plan()
        bad["search_queries"] = ["one"]
        with pytest.raises(WorkflowError) as exc:  # edited plans are re-checked by the rules
            await decide(
                database, user, RULES, approvals[0].id, decision="approve", feedback=None, edited_plan=bad
            )
        assert exc.value.status_code == 422
        edited = valid_plan()
        edited["title"] = "Edited by researcher"
        await decide(
            database,
            user,
            RULES,
            approvals[0].id,
            decision="approve",
            feedback="Tweaked title",
            edited_plan=edited,
        )
        await drain(runner, run.id)
    r, plans, _, _, _ = await _state(database, user, run.id)
    assert r.status == "waiting_approval" and r.current_stage == "gaps"
    assert [(p.version, p.author_type, p.status) for p in plans] == [
        (1, "agent", "superseded"),
        (2, "user", "approved"),
    ]
    assert plans[1].content["title"] == "Edited by researcher" and plans[1].based_on == plans[0].id


async def test_transient_error_is_retried(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    llm = FakeLLM([LLMCallError("overloaded", retryable=True), valid_plan()])
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(llm) as runner:
        assert await drain(runner, run.id) == 2
    r, _, _, events, _ = await _state(database, user, run.id)
    assert r.status == "waiting_approval" and "retry.scheduled" in events
    async with database.user_transaction(user) as s:
        stages = (
            await s.scalars(
                select(StageExecution)
                .where(StageExecution.run_id == run.id, StageExecution.stage == "planning")
                .order_by(StageExecution.attempt)
            )
        ).all()
        calls = (
            await s.scalars(select(LLMCall.status).where(LLMCall.run_id == run.id).order_by(LLMCall.id))
        ).all()
    assert [(st.attempt, st.status) for st in stages] == [(1, "failed"), (2, "waiting_approval")]
    assert list(calls) == ["error", "ok"]


async def test_permanent_failure_is_reported(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(None) as runner:  # no LLM configured
        assert await drain(runner, run.id) == 1
    r, _, _, events, project = await _state(database, user, run.id)
    assert r.status == "failed" and "GROQ_API_KEY" in (r.error or "")
    assert events[-2:] == ["run.failed", "controller.finding"] and project.status == "paused"


async def test_crash_recovery_from_expired_lease(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    run = await start_run(database, user, project_id, OPTS)
    crashed = await jobs.claim(database, "worker-that-dies", run_id=run.id)  # claimed, never finished
    assert crashed is not None
    async with database.system_transaction() as s:
        await s.execute(
            update(Job).where(Job.id == crashed.id).values(locked_until=text("now() - interval '1 second'"))
        )
    assert await jobs.claim(database, "other", run_id=run.id) is None  # still locked until reclaimed
    assert crashed.id in await jobs.reclaim_stale(database)
    async with make_runner(FakeLLM([valid_plan()])) as runner:
        assert await drain(runner, run.id) == 1
    r, _, _, _, _ = await _state(database, user, run.id)
    assert r.status == "waiting_approval"
    async with database.system_transaction() as s:
        job = await s.get(Job, crashed.id)
    assert (
        job is not None
        and job.status == "succeeded"
        and job.attempts == 2
        and "lease expired" in (job.last_error or "")
    )


async def test_resume_survives_new_runner_process(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    """Interrupt in one runner, resume in a fresh one: state comes from the Postgres checkpoint."""
    user, project_id = user_project
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(FakeLLM([valid_plan()])) as first:
        await drain(first, run.id)
    _, _, approvals, _, _ = await _state(database, user, run.id)
    await decide(database, user, RULES, approvals[0].id, decision="approve", feedback=None, edited_plan=None)
    async with make_runner(FakeLLM([])) as second:  # would fail if it re-planned
        await drain(second, run.id)
    r, _, _, _, _ = await _state(database, user, run.id)
    assert r.status == "waiting_approval" and r.current_stage == "gaps"


async def test_start_guards(database: Database) -> None:
    user, project_id = await make_user_project(database, question=None)
    with pytest.raises(WorkflowError) as exc:
        await start_run(database, user, project_id, OPTS)
    assert exc.value.status_code == 422
    user2, project2 = await make_user_project(database)
    await start_run(database, user2, project2, OPTS)
    with pytest.raises(WorkflowError) as exc:
        await start_run(database, user2, project2, OPTS)
    assert exc.value.status_code == 409
    with pytest.raises(WorkflowError) as exc:  # other user's project
        await start_run(database, user, project2, OPTS)
    assert exc.value.status_code == 404
    with pytest.raises(WorkflowError) as exc:
        await start_run(database, user2, project2, type(OPTS)(agent_model="x", llm_configured=False))
    assert exc.value.status_code == 503


async def test_cancel_run(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(FakeLLM([valid_plan()])) as runner:
        await drain(runner, run.id)
        _, _, approvals, _, _ = await _state(database, user, run.id)
        cancelled = await cancel_run(database, user, run.id)
        assert cancelled.status == "cancelled"
        _, _, approvals, events, _project = await _state(database, user, run.id)
        assert approvals[0].status == ApprovalStatus.cancelled and events[-1] == "run.cancelled"
        with pytest.raises(WorkflowError):
            await decide(
                database, user, RULES, approvals[0].id, decision="approve", feedback=None, edited_plan=None
            )
        await start_run(database, user, project_id, OPTS)  # a new run is allowed again


async def test_workflow_data_is_private(
    database: Database, make_runner, user_project, sync_conn_factory
) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(FakeLLM([valid_plan()])) as runner:
        await drain(runner, run.id)
    other, _ = await make_user_project(database)
    async with database.user_transaction(other) as s:
        assert await s.get(WorkflowRun, run.id) is None
        for model in (AgentEvent, ResearchPlan, Approval, LLMCall, RuleEvaluationRow, StageExecution):
            assert (await s.scalars(select(model).where(model.run_id == run.id))).all() == [], model.__name__
    with sync_conn_factory() as conn, conn.cursor() as cur:
        cur.execute("select set_config('request.jwt.claims', %s, true)", (f'{{"sub": "{user.user_id}"}}',))
        cur.execute("set local role authenticated")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            cur.execute("select * from jobs")  # the queue is invisible to API roles
    with sync_conn_factory() as conn, conn.cursor() as cur:
        cur.execute("select set_config('request.jwt.claims', %s, true)", (f'{{"sub": "{user.user_id}"}}',))
        cur.execute("set local role authenticated")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            cur.execute("update approvals set status = 'approved'")  # decisions only through the API
