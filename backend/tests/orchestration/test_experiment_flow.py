"""Phase 6 on real Postgres: design gate, coding with static checks + smoke runs + repair, code
gate (CODEGATE-001), sandboxed execution, failure modes, resuming and privacy. The sandbox is a
fake that never executes code (FakeRunner); E2B itself is covered by tests/sandbox."""

import uuid
from typing import Any

import pytest
from sqlalchemy import select, text

from app.core.auth import AuthenticatedUser
from app.db.models import AgentEvent, Approval, Execution, Experiment, ExperimentCode, WorkflowRun
from app.db.session import Database
from app.orchestration.service import WorkflowError, cancel_run, decide, start_run
from app.symbolic.engine import default_engine

from ..conftest import new_user_id
from .conftest import (
    OPTS,
    FakeLLM,
    FakeRunner,
    approve_gate,
    drain,
    fake_design,
    fake_experiments,
    finish_experiment,
    select_first_gap,
    valid_plan,
)

pytestmark = pytest.mark.db
RULES = default_engine()


async def _to_design_gate(
    database: Database,
    make_runner: Any,
    user: AuthenticatedUser,
    project_id: uuid.UUID,
    llm: FakeLLM,
    experiments: Any = None,
) -> tuple[uuid.UUID, Any, Any]:
    run = await start_run(database, user, project_id, OPTS)
    cm = make_runner(llm, None, experiments)
    runner = await cm.__aenter__()
    await drain(runner, run.id)
    await approve_gate(database, user, run.id, "plan")
    await drain(runner, run.id)
    await select_first_gap(database, user, run.id)
    await drain(runner, run.id)
    return run.id, cm, runner


async def _run(database: Database, user: AuthenticatedUser, run_id: uuid.UUID) -> WorkflowRun:
    async with database.user_transaction(user) as s:
        r = await s.get(WorkflowRun, run_id)
    assert r is not None
    return r


async def _events(database: Database, user: AuthenticatedUser, run_id: uuid.UUID) -> list[str]:
    async with database.user_transaction(user) as s:
        return [
            e.type
            for e in (
                await s.scalars(select(AgentEvent).where(AgentEvent.run_id == run_id).order_by(AgentEvent.id))
            ).all()
        ]


async def test_design_code_execute_end_to_end(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    llm = FakeLLM([valid_plan()])
    sandbox = FakeRunner()
    run_id, cm, runner = await _to_design_gate(
        database, make_runner, user, project_id, llm, fake_experiments(runner=sandbox)
    )
    try:
        r = await _run(database, user, run_id)
        assert r.status == "waiting_approval" and r.current_stage == "experiment_design"
        exp_id = await approve_gate(database, user, run_id, "design")
        await drain(runner, run_id)
        async with database.user_transaction(user) as s:
            exp = await s.get(Experiment, exp_id)
            code = await s.scalar(select(ExperimentCode).where(ExperimentCode.experiment_id == exp_id))
        assert exp is not None and exp.status == "approved" and exp.rules_passed
        assert code is not None and code.ready and code.status == "pending_approval"
        # attempt 1 imported requests (blocked statically, never run); attempt 2 passed the smoke run
        assert [a["smoke"] for a in code.attempts] == ["not run", "succeeded"]
        assert "CODE-002" in code.attempts[0]["problems"][0]
        assert (
            len(sandbox.requests) == 1 and sandbox.requests[0].smoke and sandbox.requests[0].timeout_s == 60
        )
        assert code.kb_citations == [] or all("verified" in c for c in code.kb_citations)
        await approve_gate(database, user, run_id, "code")
        await drain(runner, run_id)
        waiting = await _run(database, user, run_id)
        assert waiting.status == "waiting_approval" and waiting.current_stage == "report"
        await approve_gate(database, user, run_id, "report")
        await drain(runner, run_id)
    finally:
        await cm.__aexit__(None, None, None)
    r = await _run(database, user, run_id)
    assert r.status == "completed" and r.completed_through == "report"
    assert [x.smoke for x in sandbox.requests] == [True, False] and sandbox.requests[1].timeout_s == 5 * 60
    async with database.user_transaction(user) as s:
        executions = (
            await s.scalars(
                select(Execution).where(Execution.run_id == run_id).order_by(Execution.created_at)
            )
        ).all()
    assert [(e.kind, e.status) for e in executions] == [("smoke", "succeeded"), ("full", "succeeded")]
    assert (
        executions[1].results is not None and executions[1].results["conditions"][0]["name"] == "dense_only"
    )
    events = await _events(database, user, run_id)
    tail = [e for e in events if e != "llm.call"]
    assert events.count("coding.attempt") == 2 and tail[-8:] == [
        "execution.finished",
        "stage.started",
        "analysis.created",
        "stage.started",
        "report.created",
        "approval.requested",
        "approval.decided",
        "run.completed",
    ]


async def test_failing_code_cannot_be_approved_until_revised(
    database: Database, make_runner, user_project
) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    llm = FakeLLM([valid_plan()], code_script=["crash", "crash", "crash", "good"])
    run_id, cm, runner = await _to_design_gate(database, make_runner, user, project_id, llm)
    try:
        await approve_gate(database, user, run_id, "design")
        await drain(runner, run_id)
        async with database.user_transaction(user) as s:
            code = await s.scalar(select(ExperimentCode).where(ExperimentCode.run_id == run_id))
            approval = await s.scalar(
                select(Approval).where(Approval.run_id == run_id, Approval.gate == "code")
            )
        assert code is not None and not code.ready and len(code.attempts) == 3
        assert (
            all(a["smoke"] == "failed" for a in code.attempts)
            and "ValueError: boom" in code.attempts[0]["problems"][0]
        )
        assert approval is not None
        with pytest.raises(WorkflowError) as exc:
            await decide(
                database, user, RULES, approval.id, decision="approve", feedback=None, edited_plan=None
            )
        assert exc.value.status_code == 422 and exc.value.details["rule"] == "CODEGATE-001"
        await decide(
            database,
            user,
            RULES,
            approval.id,
            decision="request_revision",
            feedback="Guard against division by zero.",
            edited_plan=None,
        )
        await drain(runner, run_id)
        async with database.user_transaction(user) as s:
            versions = (
                await s.scalars(
                    select(ExperimentCode)
                    .where(ExperimentCode.run_id == run_id)
                    .order_by(ExperimentCode.version)
                )
            ).all()
        assert [(c.version, c.status, c.ready) for c in versions] == [
            (1, "superseded", False),
            (2, "pending_approval", True),
        ]
        assert versions[1].revision_feedback == "Guard against division by zero."
        await approve_gate(database, user, run_id, "code")
        await drain(runner, run_id)
        await approve_gate(database, user, run_id, "report")
        await drain(runner, run_id)
    finally:
        await cm.__aexit__(None, None, None)
    assert (await _run(database, user, run_id)).status == "completed"

    # Code written again from the same design keeps the researcher's earlier request
    again = await start_run(database, user, project_id, OPTS, "coding")
    llm2 = FakeLLM([valid_plan()], code_script=["good"])
    async with make_runner(llm2) as runner2:
        await drain(runner2, again.id)
    prompt = llm2.code_prompts[0]
    assert "Earlier requests for this design's code" in prompt
    assert "(on code v1) Guard against division by zero." in prompt


async def test_design_breaking_rules_cannot_be_approved(
    database: Database, make_runner, user_project
) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    bad = fake_design(
        metrics=[
            {"name": "accuracy", "definition": "faithfulness rated by an LLM judge", "higher_is_better": True}
        ]
    )
    llm = FakeLLM([valid_plan()], design=bad)
    run_id, cm, _runner = await _to_design_gate(database, make_runner, user, project_id, llm)
    await cm.__aexit__(None, None, None)
    async with database.user_transaction(user) as s:
        exp = await s.scalar(select(Experiment).where(Experiment.run_id == run_id))
        approval = await s.scalar(
            select(Approval).where(Approval.run_id == run_id, Approval.gate == "design")
        )
    assert exp is not None and not exp.rules_passed and exp.content["repairs"] == [["DES-002"], ["DES-002"]]
    assert llm.calls.count("ExperimentDesign") == 3
    with pytest.raises(WorkflowError) as exc:
        await decide(database, user, RULES, approval.id, decision="approve", feedback=None, edited_plan=None)  # type: ignore[union-attr]
    assert exc.value.details["rule"] == "APPROVAL-001" and "DES-002" in exc.value.details["failing_rules"]


async def test_full_run_failure_fails_the_run_and_keeps_the_record(
    database: Database, make_runner, user_project
) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    run_id, cm, runner = await _to_design_gate(
        database,
        make_runner,
        user,
        project_id,
        FakeLLM([valid_plan()]),
        fake_experiments(runner=FakeRunner(fail_full=True)),
    )
    try:
        await finish_experiment(database, user, runner, run_id)
    finally:
        await cm.__aexit__(None, None, None)
    r = await _run(database, user, run_id)
    assert r.status == "failed" and "experiment run failed" in (r.error or "")
    async with database.user_transaction(user) as s:
        full = await s.scalar(select(Execution).where(Execution.run_id == run_id, Execution.kind == "full"))
    assert (
        full is not None and full.status == "failed" and full.results is None and "boom" in full.stderr_tail
    )


async def test_sandbox_missing_or_unreachable(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    run_id, cm, runner = await _to_design_gate(
        database, make_runner, user, project_id, FakeLLM([valid_plan()]), fake_experiments(runner=None)
    )
    try:
        await approve_gate(database, user, run_id, "design")
        await drain(runner, run_id)
    finally:
        await cm.__aexit__(None, None, None)
    r = await _run(database, user, run_id)
    assert r.status == "failed" and "E2B_API_KEY" in (r.error or "")

    user2_project = await _new_project(database)
    user2, project2 = user2_project
    run2, cm2, runner2 = await _to_design_gate(
        database,
        make_runner,
        user2,
        project2,
        FakeLLM([valid_plan()]),
        fake_experiments(runner=FakeRunner(error="ServiceBusyException: try later")),
    )
    try:
        await approve_gate(database, user2, run2, "design")
        await drain(runner2, run2)  # retried with backoff, then failed after max attempts
    finally:
        await cm2.__aexit__(None, None, None)
    events = await _events(database, user2, run2)
    assert events.count("retry.scheduled") == 2 and (await _run(database, user2, run2)).status == "failed"


async def _new_project(database: Database) -> tuple[AuthenticatedUser, uuid.UUID]:
    from .conftest import make_user_project

    return await make_user_project(database)


async def test_code_gate_can_be_switched_off(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    run_id, cm, runner = await _to_design_gate(
        database,
        make_runner,
        user,
        project_id,
        FakeLLM([valid_plan()]),
        fake_experiments(require_code_approval=False),
    )
    try:
        await approve_gate(database, user, run_id, "design")
        await drain(runner, run_id)
        await approve_gate(database, user, run_id, "report")  # the final review is never skipped
        await drain(runner, run_id)
    finally:
        await cm.__aexit__(None, None, None)
    assert (await _run(database, user, run_id)).status == "completed"
    async with database.user_transaction(user) as s:
        gates = (await s.scalars(select(Approval.gate).where(Approval.run_id == run_id))).all()
    assert "code" not in gates and "code.auto_approved" in await _events(database, user, run_id)


async def test_resume_from_design_and_privacy(database: Database, make_runner, user_project) -> None:  # type: ignore[no-untyped-def]
    user, project_id = user_project
    run_id, cm, runner = await _to_design_gate(
        database, make_runner, user, project_id, FakeLLM([valid_plan()])
    )
    await finish_experiment(database, user, runner, run_id)
    await cm.__aexit__(None, None, None)

    llm = FakeLLM([valid_plan()])
    again = await start_run(database, user, project_id, OPTS)  # auto → report (an analysis exists)
    assert again.config["start_from"] == "report" and again.config["analysis_id"]
    await cancel_run(database, user, again.id)
    redo = await start_run(database, user, project_id, OPTS, "design")
    assert redo.config["start_from"] == "design" and redo.config["selected_gap_id"]
    async with make_runner(llm) as runner2:
        await drain(runner2, redo.id)
    assert llm.calls == ["ExperimentDesign"]  # no planning, reading or gap work redone
    r = await _run(database, user, redo.id)
    assert r.status == "waiting_approval" and r.current_stage == "experiment_design"

    stranger = AuthenticatedUser(user_id=new_user_id(), role="researcher", email=None)
    async with database.user_transaction(stranger) as s:
        assert (await s.scalars(select(Experiment))).all() == []
        assert (await s.scalars(select(ExperimentCode))).all() == []
        assert (await s.execute(text("select count(*) from public.executions"))).scalar() == 0
