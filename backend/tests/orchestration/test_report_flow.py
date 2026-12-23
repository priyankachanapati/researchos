"""Phase 8 on real Postgres: the report is written after the analysis and waits at the ◆ final
review; a report that keeps failing a blocking rule cannot be approved (APPROVAL-001); revision
with feedback builds on the previous draft; rejection closes the run; a new report can be written
from the latest analysis without redoing anything else."""

import pytest
from sqlalchemy import select

from app.db.models import Project, Report, WorkflowRun
from app.db.session import Database
from app.orchestration.service import WorkflowError, decide, start_run
from app.symbolic.engine import default_engine

from .conftest import (
    OPTS,
    FakeLLM,
    approve_gate,
    drain,
    fake_experiments,
    finish_experiment,
    select_first_gap,
    valid_plan,
)

pytestmark = pytest.mark.db
RULES = default_engine()

FILLER = (
    "Every statement in this section restates the approved research record, and nothing in it was "
    "estimated or recomputed by the writer of the report for this project or for any of its runs."
)
INVENTED = {
    "title": "Fusion wins",
    "abstract": f"Fusion improved precision by 37% [P99]. {FILLER}",
    "introduction": f"This is the first study of fusion for documentation. {FILLER}",
    "related_work": f"Smith et al. (2020) found large gains. {FILLER}",
    "research_gap": f"Nobody has looked at this. {FILLER}",
    "methodology": f"We used 500 questions. {FILLER}",
    "results": f"Accuracy was 0.99. {FILLER}",
    "discussion": f"The effect was significant everywhere. {FILLER}",
    "conclusion": f"Fusion is better. {FILLER}",
}


async def _to_report_gate(database: Database, make_runner, llm: FakeLLM):  # type: ignore[no-untyped-def]
    from .conftest import make_user_project

    user, project_id = await make_user_project(database)
    run = await start_run(database, user, project_id, OPTS)
    cm = make_runner(llm, None, fake_experiments())
    runner = await cm.__aenter__()
    await drain(runner, run.id)
    await approve_gate(database, user, run.id, "plan")
    await drain(runner, run.id)
    await select_first_gap(database, user, run.id)
    await drain(runner, run.id)
    await finish_experiment(database, user, runner, run.id, approve_report=False)
    return user, project_id, run.id, cm, runner


async def test_failing_report_is_blocked_then_revised_and_approved(database: Database, make_runner) -> None:  # type: ignore[no-untyped-def]
    llm = FakeLLM([valid_plan()], report_script=[INVENTED, INVENTED, INVENTED])
    user, project_id, run_id, cm, runner = await _to_report_gate(database, make_runner, llm)
    try:
        async with database.user_transaction(user) as s:
            first = await s.scalar(select(Report).where(Report.run_id == run_id))
        assert first is not None and not first.rules_passed and len(first.content["repairs"]) == 2
        assert {"REP-001", "REP-002", "REP-005"} <= set(first.content["repairs"][0])
        assert [r["key"] for r in first.references_list] == []  # an unknown key is never rendered
        from .conftest import has_pending

        assert await has_pending(database, user, run_id, "report")
        from app.db.models import Approval

        async with database.user_transaction(user) as s:
            approval = await s.scalar(
                select(Approval).where(Approval.run_id == run_id, Approval.gate == "report")
            )
        assert approval is not None
        with pytest.raises(WorkflowError) as exc:
            await decide(
                database, user, RULES, approval.id, decision="approve", feedback=None, edited_plan=None
            )
        assert exc.value.details["rule"] == "APPROVAL-001" and "REP-001" in exc.value.details["failing_rules"]
        await decide(
            database,
            user,
            RULES,
            approval.id,
            decision="request_revision",
            feedback="Use only the paper keys and the statistics you were given.",
            edited_plan=None,
        )
        await drain(runner, run_id)
        assert (
            "Use only the paper keys" in llm.report_prompts[-1]
            and "<previous_report>" in llm.report_prompts[-1]
        )
        async with database.user_transaction(user) as s:
            versions = (
                await s.scalars(select(Report).where(Report.run_id == run_id).order_by(Report.version))
            ).all()
        assert [(r.version, r.status, r.rules_passed) for r in versions] == [
            (1, "superseded", False),
            (2, "pending_approval", True),
        ]
        assert versions[1].revision_feedback and versions[1].references_list
        await approve_gate(database, user, run_id, "report")
        await drain(runner, run_id)
    finally:
        await cm.__aexit__(None, None, None)
    async with database.user_transaction(user) as s:
        run = await s.get(WorkflowRun, run_id)
        project = await s.get(Project, project_id)
        approved = await s.scalar(
            select(Report).where(Report.project_id == project_id, Report.status == "approved")
        )
    assert run is not None and run.status == "completed" and run.completed_through == "report"
    assert (
        project is not None
        and project.status == "completed"
        and approved is not None
        and approved.version == 2
    )

    # a new report from the latest analysis redoes nothing else; rejecting it closes the run
    again = await start_run(database, user, project_id, OPTS)
    assert again.config["start_from"] == "report" and again.config["stages"] == ["report"]
    llm2 = FakeLLM([valid_plan()])
    async with make_runner(llm2, None, fake_experiments()) as runner2:
        await drain(runner2, again.id)
        assert llm2.calls == ["ReportDraft", "AttributionJudgement"]
        await approve_gate(database, user, again.id, "report", decision="reject")
        await drain(runner2, again.id)
    async with database.user_transaction(user) as s:
        closed = await s.get(WorkflowRun, again.id)
        reports = (
            await s.scalars(
                select(Report.status).where(Report.project_id == project_id).order_by(Report.version)
            )
        ).all()
    assert closed is not None and closed.status == "cancelled" and "Report rejected" in (closed.error or "")
    assert list(reports) == ["superseded", "approved", "rejected"]  # the approved report is kept
