"""Phase 9 on real Postgres: the controller records findings and proposes plan changes at the ◆
plan-change gate; fault injection (failing agent → retry → failure finding → resume from the last
approved work); rollback; token budget; energy measurement and the API."""

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.db.models import (
    AgentEvent,
    ControllerFinding,
    EnergyMeasurement,
    Experiment,
    ExperimentCode,
    Report,
    ResearchPlan,
    WorkflowRun,
)
from app.db.session import Database
from app.energy.tracker import EnergyConfig, JobEnergy
from app.orchestration.service import WorkflowError, rollback, start_run
from app.symbolic.engine import default_engine

from .conftest import (
    OPTS,
    FakeLLM,
    approve_gate,
    drain,
    finish_experiment,
    has_pending,
    make_user_project,
    select_first_gap,
    valid_plan,
)

pytestmark = pytest.mark.db
RULES = default_engine()


async def _events(database: Database, user: Any, run_id: uuid.UUID) -> list[AgentEvent]:
    async with database.user_transaction(user) as s:
        return list(
            (
                await s.scalars(select(AgentEvent).where(AgentEvent.run_id == run_id).order_by(AgentEvent.id))
            ).all()
        )


async def test_controller_proposes_plan_changes_behind_a_gate(database: Database, make_runner) -> None:  # type: ignore[no-untyped-def]
    user, project_id = await make_user_project(database)
    llm = FakeLLM([valid_plan()])
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(llm, max_plan_changes=2) as runner:
        await drain(runner, run.id)
        await approve_gate(database, user, run.id, "plan")
        await drain(runner, run.id)
        # the 4-paper review trips CTL-QUAL-001 (error) → plan change proposed, waiting for a human
        assert await has_pending(database, user, run.id, "plan_change")
        assert not await has_pending(database, user, run.id, "gap")
        async with database.user_transaction(user) as s:
            findings = (
                await s.scalars(select(ControllerFinding).where(ControllerFinding.run_id == run.id))
            ).all()
            proposal = await s.scalar(
                select(ResearchPlan).where(
                    ResearchPlan.run_id == run.id, ResearchPlan.author_id == "research-controller"
                )
            )
        codes = {f.code for f in findings}
        assert "CTL-QUAL-001" in codes and {f.kind for f in findings} >= {"quality", "bias"}
        assert (
            proposal is not None and proposal.status == "pending_approval" and proposal.based_on is not None
        )
        assert "CTL-QUAL-001" in (proposal.revision_feedback or "")
        # revise: the proposal is redrafted with the researcher's words
        await approve_gate(
            database,
            user,
            run.id,
            "plan_change",
            decision="request_revision",
            feedback="Keep the scope narrow.",
        )
        await drain(runner, run.id)
        assert "Keep the scope narrow." in llm.prompts[-1]
        # approve: the new plan becomes the approved plan and the literature review runs again
        await approve_gate(database, user, run.id, "plan_change")
        await drain(runner, run.id)
        async with database.user_transaction(user) as s:
            plans = (
                await s.scalars(
                    select(ResearchPlan)
                    .where(ResearchPlan.project_id == project_id)
                    .order_by(ResearchPlan.version)
                )
            ).all()
            addressed = (
                await s.scalars(
                    select(ControllerFinding.status).where(
                        ControllerFinding.code == "CTL-QUAL-001", ControllerFinding.run_id == run.id
                    )
                )
            ).all()
        assert [p.status for p in plans] == ["superseded", "superseded", "approved", "pending_approval"]
        assert "addressed" in addressed
        # the repeated review trips the same rule; this time the researcher declines → gaps continue
        await approve_gate(database, user, run.id, "plan_change", decision="reject")
        await drain(runner, run.id)
        assert await has_pending(database, user, run.id, "gap")
    types = [e.type for e in await _events(database, user, run.id)]
    assert types.count("controller.reviewed") == 2
    assert types.count("synthesis.created") == 2  # the literature review really ran twice


async def test_fault_injection_retry_then_failure_then_resume(database: Database, make_runner) -> None:  # type: ignore[no-untyped-def]
    user, project_id = await make_user_project(database)
    # transient failure: retried with backoff, then succeeds
    llm = FakeLLM([RuntimeError("provider hiccup"), valid_plan()])
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(llm) as runner:
        await drain(runner, run.id)
    types = [e.type for e in await _events(database, user, run.id)]
    assert "retry.scheduled" in types and await has_pending(database, user, run.id, "plan")

    # permanent failure later on: the run fails, the controller records where to resume
    await approve_gate(database, user, run.id, "plan")
    async with make_runner(
        FakeLLM([valid_plan()], analysis_error=ValueError("paper analysis broke"))
    ) as runner:
        await drain(runner, run.id)
    async with database.user_transaction(user) as s:
        r = await s.get(WorkflowRun, run.id)
        failure = await s.scalar(
            select(ControllerFinding).where(
                ControllerFinding.run_id == run.id, ControllerFinding.kind == "failure"
            )
        )
    assert r is not None and r.status == "failed"
    assert (
        failure is not None
        and failure.code == "CTL-FAIL-001"
        and failure.evidence["resume_from"] == "planning"
    )
    assert "resumes from the last approved work (planning)" in failure.recommendation
    # resume: the next run starts from the last approved artifact, not from scratch
    again = await start_run(database, user, project_id, OPTS)
    assert again.config["start_from"] == "literature" and again.config["approved_plan_id"]


async def test_rollback_supersedes_later_approvals_and_redoes(database: Database, make_runner) -> None:  # type: ignore[no-untyped-def]
    user, project_id = await make_user_project(database)
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(FakeLLM([valid_plan()])) as runner:
        await drain(runner, run.id)
        await approve_gate(database, user, run.id, "plan")
        await drain(runner, run.id)
        await select_first_gap(database, user, run.id)
        await drain(runner, run.id)
        await finish_experiment(
            database, user, runner, run.id
        )  # design, code, run, analysis, report approved
    async with database.user_transaction(user) as s:
        before = {
            m.__name__: len((await s.scalars(select(m).where(m.project_id == project_id))).all())
            for m in (Experiment, ExperimentCode, Report)
        }

    back = await rollback(database, user, project_id, OPTS, "design")
    assert back.config["start_from"] == "design" and back.config["selected_gap_id"]
    with pytest.raises(WorkflowError) as exc:  # one rollback at a time
        await rollback(database, user, project_id, OPTS, "coding")
    assert exc.value.status_code == 409
    async with database.user_transaction(user) as s:
        statuses = {
            m.__name__: sorted((await s.scalars(select(m.status).where(m.project_id == project_id))).all())
            for m in (Experiment, ExperimentCode, Report)
        }
        after = {
            m.__name__: len((await s.scalars(select(m).where(m.project_id == project_id))).all())
            for m in (Experiment, ExperimentCode, Report)
        }
    assert after == before  # nothing deleted
    assert "approved" not in statuses["Experiment"] + statuses["ExperimentCode"] + statuses["Report"]
    types = [e.type for e in await _events(database, user, back.id)]
    assert "run.rolled_back" in types
    async with make_runner(FakeLLM([valid_plan()])) as runner:
        await drain(runner, back.id)
    assert await has_pending(database, user, back.id, "design")  # redone from the last approved gap


async def test_token_budget_stops_a_stage(database: Database, make_runner) -> None:  # type: ignore[no-untyped-def]
    user, project_id = await make_user_project(database)
    run = await start_run(database, user, project_id, OPTS)
    async with make_runner(FakeLLM([valid_plan()]), token_budget=1000) as runner:
        await drain(runner, run.id)
        await approve_gate(database, user, run.id, "plan")  # planning used 1,350 fake tokens
        await drain(runner, run.id)
    async with database.user_transaction(user) as s:
        r = await s.get(WorkflowRun, run.id)
        f = await s.scalar(
            select(ControllerFinding).where(
                ControllerFinding.run_id == run.id, ControllerFinding.kind == "failure"
            )
        )
    assert r is not None and r.status == "failed" and "1,350 of its 1,000" in (r.error or "")
    assert f is not None and "RUN_TOKEN_BUDGET" in f.description


@pytest.fixture
async def api(verifier, database: Database):  # type: ignore[no-untyped-def]
    from .test_workflow_api import _client

    async for c in _client(verifier, database, "test-key"):
        yield c


async def test_energy_measurement_findings_and_api(
    database: Database, make_runner, api: httpx.AsyncClient, make_token
) -> None:  # type: ignore[no-untyped-def]
    from ..conftest import new_user_id

    owner_id = new_user_id()
    h = {"Authorization": f"Bearer {make_token(owner_id)}"}
    pid = (
        await api.post(
            "/v1/projects",
            json={"title": "Energy", "domain": "ai_ml", "research_question": "Does fusion help retrieval?"},
            headers=h,
        )
    ).json()["id"]
    run = (await api.post(f"/v1/projects/{pid}/runs", headers=h)).json()
    async with make_runner(FakeLLM([valid_plan()])) as runner:
        await drain(runner, uuid.UUID(run["id"]))
    # a real CodeCarbon measurement around some local work, attributed to the run
    async with JobEnergy(database, EnergyConfig(True, "IND"), uuid.UUID(run["id"]), 1):
        sum(i * i for i in range(300_000))
    async with database.system_transaction() as s:
        m = await s.scalar(select(EnergyMeasurement).where(EnergyMeasurement.run_id == uuid.UUID(run["id"])))
    assert m is not None and m.energy_kwh is not None and m.energy_kwh > 0 and m.emissions_kg is not None
    assert m.method.startswith("codecarbon") and m.country_iso == "IND" and m.duration_s > 0

    summary = (await api.get(f"/v1/projects/{pid}/energy", headers=h)).json()
    planning = next(st for st in summary["stages"] if st["stage"] == "planning")
    assert planning["calls"] == 1 and planning["input_tokens"] == 900 and planning["output_tokens"] == 450
    assert summary["totals"]["measured_jobs"] == 1 and summary["totals"]["local_energy_kwh"] > 0
    assert (
        "Not estimated" in summary["methods"]["llm_energy"]
        and "codecarbon" in summary["methods"]["local_energy"]
    )

    # findings: list, dismiss, privacy
    from app.db.models import ControllerFinding as CF

    async with database.system_transaction() as s:
        r = await s.get(WorkflowRun, uuid.UUID(run["id"]))
        f = CF(
            project_id=r.project_id,
            owner_id=r.owner_id,
            run_id=r.id,
            kind="bias",
            severity="warning",
            code="CTL-BIAS-003",
            title="Preprint share",
            description="d",
        )  # type: ignore[union-attr]
        s.add(f)
    findings = (await api.get(f"/v1/projects/{pid}/findings", headers=h)).json()
    assert [x["code"] for x in findings] == ["CTL-BIAS-003"] and findings[0]["status"] == "open"
    dismissed = await api.patch(f"/v1/findings/{findings[0]['id']}", json={"status": "dismissed"}, headers=h)
    assert dismissed.status_code == 200 and dismissed.json()["status"] == "dismissed"
    other = {"Authorization": f"Bearer {make_token(new_user_id())}"}
    for path in (f"/v1/projects/{pid}/findings", f"/v1/projects/{pid}/energy"):
        assert (await api.get(path, headers=other)).status_code == 404
    assert (
        await api.patch(f"/v1/findings/{findings[0]['id']}", json={"status": "open"}, headers=other)
    ).status_code == 404
    busy = await api.post(f"/v1/projects/{pid}/rollback", json={"to": "design"}, headers=h)
    assert busy.status_code == 409  # the plan is still waiting for approval
    assert [a["gate"] for a in (await api.get("/v1/approvals", headers=h)).json()] == ["plan"]
    evaluation = (await api.get(f"/v1/projects/{pid}/evaluation", headers=h)).json()
    assert set(evaluation) == {"traceability", "repeatability", "efficiency"}
    assert evaluation["efficiency"]["model_calls"] == 1 and evaluation["efficiency"]["tokens_total"] == 1350
    assert evaluation["repeatability"]["runs_with_seed_model_and_rule_versions"]["value"] == 1.0
    assert (await api.get(f"/v1/projects/{pid}/evaluation", headers=other)).status_code == 404
