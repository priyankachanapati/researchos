"""User-facing workflow operations (used by the API and tests).

Authorization: every operation first reads the target through `user_transaction` (RLS),
so a user can only act on their own projects, runs and approvals. Writes the user may not
make directly (runs, jobs, plans) then happen in a system transaction attributed to the user.
"""

import random
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.agents.planning import ResearchPlanDraft, required_stages
from app.core.auth import AuthenticatedUser
from app.db import repositories as repo
from app.db.models import (
    ACTIVE_RUN_STATUSES,
    Approval,
    ApprovalStatus,
    Execution,
    Experiment,
    ExperimentCode,
    GapSet,
    Job,
    Project,
    ProjectStatus,
    ResearchGap,
    ResearchPlan,
    ResearchStage,
    ResultAnalysis,
    RunStatus,
    Synthesis,
    WorkflowRun,
)
from app.db.session import Database
from app.orchestration import jobs, store
from app.orchestration.store import RunRef
from app.symbolic.engine import RuleEngine

Decision = Literal["approve", "reject", "request_revision"]


class WorkflowError(Exception):
    def __init__(self, status_code: int, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.details = details


@dataclass(frozen=True)
class StartOptions:
    agent_model: str
    llm_configured: bool
    agents_enabled: bool = True  # kill switch
    max_active_runs_per_user: int = 0  # 0 = no limit (tests); the API passes the configured limits
    max_runs_per_user_per_day: int = 0
    max_tokens_per_user_per_day: int = 0


async def check_user_limits(s: Any, user: AuthenticatedUser, opts: StartOptions) -> None:
    """Per-user limits on runs and model spend (SECURITY_DOCUMENTATION.md, Phase 10)."""
    since = datetime.now(UTC) - timedelta(days=1)
    if opts.max_active_runs_per_user:
        active = int(
            await s.scalar(
                select(func.count())
                .select_from(WorkflowRun)
                .where(WorkflowRun.owner_id == user.user_id, WorkflowRun.status.in_(ACTIVE_RUN_STATUSES))
            )
            or 0
        )
        if active >= opts.max_active_runs_per_user:
            raise WorkflowError(
                429,
                f"You already have {active} active run(s) (limit {opts.max_active_runs_per_user}); "
                "finish or cancel one first.",
            )
    if opts.max_runs_per_user_per_day:
        today = int(
            await s.scalar(
                select(func.count())
                .select_from(WorkflowRun)
                .where(WorkflowRun.owner_id == user.user_id, WorkflowRun.created_at >= since)
            )
            or 0
        )
        if today >= opts.max_runs_per_user_per_day:
            raise WorkflowError(
                429, f"Daily run limit reached ({opts.max_runs_per_user_per_day} runs in 24 hours)."
            )
    if opts.max_tokens_per_user_per_day:
        from app.db.models import LLMCall

        used = int(
            await s.scalar(
                select(
                    func.coalesce(
                        func.sum(
                            func.coalesce(LLMCall.input_tokens, 0) + func.coalesce(LLMCall.output_tokens, 0)
                        ),
                        0,
                    )
                ).where(LLMCall.owner_id == user.user_id, LLMCall.created_at >= since)
            )
            or 0
        )
        if used >= opts.max_tokens_per_user_per_day:
            raise WorkflowError(
                429,
                f"Daily model budget reached ({used:,} of {opts.max_tokens_per_user_per_day:,} tokens "
                "in 24 hours).",
            )


StartFrom = Literal["auto", "planning", "literature", "gaps", "design", "coding", "analysis", "report"]
_PIPELINE = [
    "planning",
    "literature",
    "synthesis",
    "gaps",
    "experiment_design",
    "coding",
    "results",
    "report",
]
STAGES_FROM = {
    "planning": _PIPELINE,
    "literature": _PIPELINE[1:],
    "gaps": _PIPELINE[3:],
    "design": _PIPELINE[4:],
    "coding": _PIPELINE[5:],
    "analysis": _PIPELINE[6:],
    "report": _PIPELINE[7:],
}
QUEUED_NOTE = {
    "planning": "",
    "literature": " (continuing from the approved plan)",
    "gaps": " (continuing from the synthesis)",
    "design": " (continuing from the selected gap)",
    "coding": " (continuing from the approved experiment design)",
    "analysis": " (re-analysing the latest successful experiment run)",
    "report": " (writing the report from the latest results analysis)",
}
STAGE_OF = {
    "planning": "planning",
    "literature": "literature",
    "gaps": "gaps",
    "design": "experiment_design",
    "coding": "coding",
    "analysis": "results",
    "report": "report",
}


async def approved_plan_for(s: Any, project_id: uuid.UUID, question_version: int) -> ResearchPlan | None:
    """The approved plan made for the project's *current* question version, if any."""
    plan: ResearchPlan | None = await s.scalar(
        select(ResearchPlan)
        .join(WorkflowRun, WorkflowRun.id == ResearchPlan.run_id)
        .where(
            ResearchPlan.project_id == project_id,
            ResearchPlan.status == "approved",
            WorkflowRun.question_version == question_version,
        )
        .order_by(ResearchPlan.version.desc())
        .limit(1)
    )
    return plan


async def synthesis_for(s: Any, project_id: uuid.UUID, question_version: int) -> Synthesis | None:
    """The latest synthesis produced for the project's *current* question version, if any."""
    syn: Synthesis | None = await s.scalar(
        select(Synthesis)
        .join(WorkflowRun, WorkflowRun.id == Synthesis.run_id)
        .where(Synthesis.project_id == project_id, WorkflowRun.question_version == question_version)
        .order_by(Synthesis.version.desc())
        .limit(1)
    )
    return syn


async def selected_gap_for(s: Any, project_id: uuid.UUID, question_version: int) -> GapSet | None:
    found: GapSet | None = await s.scalar(
        select(GapSet)
        .join(WorkflowRun, WorkflowRun.id == GapSet.run_id)
        .where(
            GapSet.project_id == project_id,
            GapSet.status == "selected",
            WorkflowRun.question_version == question_version,
        )
        .order_by(GapSet.version.desc())
        .limit(1)
    )
    return found


async def approved_experiment_for(s: Any, project_id: uuid.UUID, question_version: int) -> Experiment | None:
    found: Experiment | None = await s.scalar(
        select(Experiment)
        .join(WorkflowRun, WorkflowRun.id == Experiment.run_id)
        .where(
            Experiment.project_id == project_id,
            Experiment.status == "approved",
            WorkflowRun.question_version == question_version,
        )
        .order_by(Experiment.version.desc())
        .limit(1)
    )
    return found


async def succeeded_execution_for(s: Any, experiment_id: uuid.UUID) -> Execution | None:
    """The latest successful full run of approved code for this experiment design."""
    found: Execution | None = await s.scalar(
        select(Execution)
        .join(ExperimentCode, ExperimentCode.id == Execution.code_id)
        .where(
            ExperimentCode.experiment_id == experiment_id,
            ExperimentCode.status == "approved",
            Execution.kind == "full",
            Execution.status == "succeeded",
        )
        .order_by(Execution.created_at.desc())
        .limit(1)
    )
    return found


async def analysis_for(s: Any, execution_id: uuid.UUID) -> ResultAnalysis | None:
    """The latest analysis of this successful run."""
    found: ResultAnalysis | None = await s.scalar(
        select(ResultAnalysis)
        .where(ResultAnalysis.execution_id == execution_id)
        .order_by(ResultAnalysis.version.desc())
        .limit(1)
    )
    return found


async def start_run(
    db: Database,
    user: AuthenticatedUser,
    project_id: uuid.UUID,
    opts: StartOptions,
    start_from: StartFrom = "auto",
) -> WorkflowRun:
    if not opts.agents_enabled:
        raise WorkflowError(503, "Research agents are paused by the administrator; try again later.")
    if not opts.llm_configured:
        raise WorkflowError(
            503, "Agents are not configured on this server (set GROQ_API_KEY and/or GEMINI_API_KEY)."
        )
    async with db.user_transaction(user) as s:
        project = await repo.get_project(s, user, project_id)
        if project is None:
            raise WorkflowError(404, "Project not found")
        if project.status == ProjectStatus.archived:
            raise WorkflowError(409, "Restore the project before starting research.")
        questions = await repo.latest_questions(s, [project_id])
        question = questions.get(project_id)
        if question is None:
            raise WorkflowError(422, "Add a research question before starting research.")
        active = await s.scalar(
            select(WorkflowRun.id).where(
                WorkflowRun.project_id == project_id, WorkflowRun.status.in_(ACTIVE_RUN_STATUSES)
            )
        )
        if active is not None:
            raise WorkflowError(
                409, "A workflow is already running for this project.", {"run_id": str(active)}
            )
        await check_user_limits(s, user, opts)
        approved = await approved_plan_for(s, project_id, question.version)
        synthesis = await synthesis_for(s, project_id, question.version) if approved else None
        gap_set = await selected_gap_for(s, project_id, question.version) if synthesis else None
        experiment = await approved_experiment_for(s, project_id, question.version) if gap_set else None
        execution = await succeeded_execution_for(s, experiment.id) if experiment else None
        analysis = await analysis_for(s, execution.id) if execution else None
        needs = {
            "literature": (approved, "Approve a research plan for the current question first."),
            "gaps": (synthesis, "Complete a literature review and synthesis before identifying gaps."),
            "design": (gap_set, "Select a research gap before designing the experiment."),
            "coding": (experiment, "Approve an experiment design before generating code."),
            "analysis": (
                execution,
                "Run the approved experiment code successfully before analysing results.",
            ),
            "report": (analysis, "Analyse the latest successful run before writing the report."),
        }
        if start_from in needs and needs[start_from][0] is None:
            raise WorkflowError(409, needs[start_from][1])
        if (
            start_from in ("literature", "gaps", "design", "coding", "analysis", "report")
            and approved is None
        ):
            raise WorkflowError(409, "Approve a research plan for the current question first.")
        if start_from == "auto":
            begin = (
                "report"
                if analysis
                else "analysis"
                if execution
                else "coding"
                if experiment
                else "design"
                if gap_set
                else "gaps"
                if synthesis
                else "literature"
                if approved
                else "planning"
            )
        else:
            begin = start_from
        approved_id = str(approved.id) if (approved is not None and begin != "planning") else None
        synthesis_id = (
            str(synthesis.id)
            if (synthesis is not None and begin in ("gaps", "design", "coding", "analysis", "report"))
            else None
        )
        selected_gap_id = (
            str(gap_set.selected_gap_id)
            if (gap_set is not None and begin in ("design", "coding", "analysis", "report"))
            else None
        )
        experiment_id = (
            str(experiment.id)
            if (experiment is not None and begin in ("coding", "analysis", "report"))
            else None
        )
        execution_id = (
            str(execution.id) if (execution is not None and begin in ("analysis", "report")) else None
        )
        analysis_id = str(analysis.id) if (analysis is not None and begin == "report") else None

    seed = random.SystemRandom().randrange(2**31)  # recorded for reproducibility (G10)
    try:
        async with db.system_transaction(actor_type="user", actor_id=user.user_id) as s:
            run = WorkflowRun(
                project_id=project_id,
                owner_id=user.user_id,
                question_version=question.version,
                seed=seed,
                config={
                    "agent_model": opts.agent_model,
                    "start_from": begin,
                    "approved_plan_id": approved_id,
                    "synthesis_id": synthesis_id,
                    "selected_gap_id": selected_gap_id,
                    "experiment_id": experiment_id,
                    "execution_id": execution_id,
                    "analysis_id": analysis_id,
                    "stages": STAGES_FROM[begin],
                    "rules": [
                        "plan.toml v1",
                        "literature.toml v1",
                        "gaps.toml v1",
                        "experiments.toml v1",
                        "analysis.toml v1",
                        "report.toml v1",
                    ],
                },
            )
            s.add(run)
            await s.flush()
            await s.refresh(run)
            await jobs.enqueue(
                s,
                kind="run.start",
                run_id=run.id,
                payload={
                    "start_from": begin,
                    "approved_plan_id": approved_id,
                    "synthesis_id": synthesis_id,
                    "selected_gap_id": selected_gap_id,
                    "experiment_id": experiment_id,
                    "execution_id": execution_id,
                    "analysis_id": analysis_id,
                },
            )
            await store.set_project_workflow(
                s,
                project_id,
                ProjectStatus.active,
                ResearchStage(STAGE_OF[begin]),
            )
            await store.emit(
                s,
                RunRef(run.id, project_id, user.user_id),
                agent="workflow-engine",
                type="run.queued",
                message=f"Research run queued for question v{question.version}" + QUEUED_NOTE[begin],
                payload={"seed": seed, "model": opts.agent_model, "start_from": begin},
            )
    except IntegrityError as exc:  # partial unique index: lost a race with another start
        raise WorkflowError(409, "A workflow is already running for this project.") from exc
    return run


async def decide(
    db: Database,
    user: AuthenticatedUser,
    rules: RuleEngine,
    approval_id: uuid.UUID,
    *,
    decision: Decision,
    feedback: str | None,
    edited_plan: dict[str, Any] | None,
    selected_gap_id: uuid.UUID | None = None,
) -> Approval:
    feedback = feedback.strip() if feedback else None
    if decision == "request_revision" and not feedback:
        raise WorkflowError(422, "Explain what should change so the agent can revise it.")
    if edited_plan is not None and decision != "approve":
        raise WorkflowError(422, "An edited plan can only be submitted with an approval.")

    edited: ResearchPlanDraft | None = None
    edited_evals: list[Any] = []
    plan: ResearchPlan | None = None
    async with db.user_transaction(user) as s:
        approval = await s.scalar(select(Approval).where(Approval.id == approval_id))
        if approval is None:
            raise WorkflowError(404, "Approval not found")
        if approval.status != ApprovalStatus.pending:
            raise WorkflowError(409, f"This approval was already {approval.status.value.replace('_', ' ')}.")
        gate = str(getattr(approval.gate, "value", approval.gate))
        ctx: dict[str, Any] = {"decision": decision, "gate": gate, "failing_rules": []}

        if gate == "plan":
            if selected_gap_id is not None:
                raise WorkflowError(422, "selected_gap_id applies only to gap selection.")
            plan = await s.get(ResearchPlan, approval.target_id)
            project = await s.get(Project, approval.project_id)
            assert plan is not None and project is not None
            questions = await repo.latest_questions(s, [project.id])
            question_text = questions[project.id].text if project.id in questions else ""
            if edited_plan is not None:
                try:
                    edited = ResearchPlanDraft.model_validate(edited_plan)
                except ValidationError as exc:
                    raise WorkflowError(
                        422, "The edited plan is not valid.", exc.errors(include_url=False)
                    ) from exc
                plan_ctx = {
                    "domain": project.domain,
                    "question": question_text,
                    "required_stages": required_stages(project.domain),
                }
                edited_evals = rules.evaluate("research_plan", edited, plan_ctx)
                failing = [e.rule.id for e in edited_evals if e.blocking]
            else:
                failing = await store.failing_rules(s, plan.id)
            ctx["failing_rules"] = failing if decision == "approve" else []
        elif gate == "gap":
            if edited_plan is not None:
                raise WorkflowError(422, "edited_plan applies only to plan approval.")
            gap_ids = (
                await s.scalars(select(ResearchGap.id).where(ResearchGap.gap_set_id == approval.target_id))
            ).all()
            ctx["gap_ids"] = [str(g) for g in gap_ids]
            ctx["selected_gap_id"] = str(selected_gap_id) if selected_gap_id else None
        elif gate == "design":
            if edited_plan is not None or selected_gap_id is not None:
                raise WorkflowError(422, "edited_plan and selected_gap_id do not apply to design approval.")
            failing = await store.failing_rules(s, approval.target_id)
            ctx["failing_rules"] = failing if decision == "approve" else []
        elif gate == "code":
            if edited_plan is not None or selected_gap_id is not None:
                raise WorkflowError(422, "edited_plan and selected_gap_id do not apply to code approval.")
            code = await s.get(ExperimentCode, approval.target_id)
            ctx["code_ready"] = bool(code and code.ready)
        elif gate == "plan_change":
            if edited_plan is not None or selected_gap_id is not None:
                raise WorkflowError(422, "edited_plan and selected_gap_id do not apply to a plan change.")
            failing = await store.failing_rules(s, approval.target_id)
            ctx["failing_rules"] = failing if decision == "approve" else []
        elif gate == "report":
            if edited_plan is not None or selected_gap_id is not None:
                raise WorkflowError(422, "edited_plan and selected_gap_id do not apply to the final review.")
            failing = await store.failing_rules(s, approval.target_id)
            ctx["failing_rules"] = failing if decision == "approve" else []
        else:
            raise WorkflowError(422, f"Decisions for the {gate} gate are not supported yet.")

        gate_evals = rules.evaluate("approval_decision", approval, ctx)
        blocked = [e for e in gate_evals if e.blocking]
        if blocked:
            raise WorkflowError(
                422,
                blocked[0].explanation,
                {"rule": blocked[0].rule.id, "failing_rules": ctx["failing_rules"]},
            )

    status = {
        "approve": ApprovalStatus.approved,
        "reject": ApprovalStatus.rejected,
        "request_revision": ApprovalStatus.revision_requested,
    }[decision]
    ref = RunRef(approval.run_id, approval.project_id, user.user_id)
    # One atomic transaction: decision + (edited plan) + rule trace + resume job.
    async with db.system_transaction(actor_type="user", actor_id=user.user_id) as s:
        locked = await s.scalar(select(Approval).where(Approval.id == approval_id).with_for_update())
        if locked is None or locked.status != ApprovalStatus.pending:
            raise WorkflowError(409, "This approval was decided in the meantime.")
        await s.execute(
            update(Approval)
            .where(Approval.id == approval_id)
            .values(status=status, feedback=feedback, decided_by=user.user_id, decided_at=datetime.now(UTC))
        )
        approved_plan_id = plan.id if plan is not None else None
        if edited is not None and plan is not None:
            new_plan = await store.save_plan(
                s,
                ref,
                content=edited.model_dump(mode="json"),
                rules_passed=True,
                author_type="user",
                author_id=user.user_id,
                based_on=plan.id,
                revision_feedback=feedback,
            )
            await store.save_evaluations(
                s,
                ref,
                stage_execution_id=None,
                target_type="research_plan",
                target_id=new_plan.id,
                evaluations=edited_evals,
            )
            approved_plan_id = new_plan.id
        await store.save_evaluations(
            s,
            ref,
            stage_execution_id=None,
            target_type="approval",
            target_id=approval_id,
            evaluations=gate_evals,
        )
        approving = decision == "approve"
        await jobs.enqueue(
            s,
            kind="run.resume",
            run_id=approval.run_id,
            payload={
                "decision": {
                    "decision": decision,
                    "feedback": feedback,
                    "approval_id": str(approval_id),
                    "approved_plan_id": str(approved_plan_id) if approving and approved_plan_id else None,
                    "selected_gap_id": str(selected_gap_id) if approving and selected_gap_id else None,
                    "edited": edited is not None,
                }
            },
        )
    async with db.user_transaction(user) as s:
        refreshed = await s.get(Approval, approval_id)
        assert refreshed is not None
        return refreshed


async def cancel_run(db: Database, user: AuthenticatedUser, run_id: uuid.UUID) -> WorkflowRun:
    async with db.user_transaction(user) as s:
        run = await s.get(WorkflowRun, run_id)
        if run is None:
            raise WorkflowError(404, "Run not found")
        if run.status not in ACTIVE_RUN_STATUSES:
            raise WorkflowError(409, f"The run is already {run.status.value}.")
    async with db.system_transaction(actor_type="user", actor_id=user.user_id) as s:
        await store.set_run(
            s, run_id, status=RunStatus.cancelled, error="Cancelled by researcher", finished_at=store.now()
        )
        await store.cancel_pending_approvals(s, run_id)
        await s.execute(
            update(Job)
            .where(Job.run_id == run_id, Job.status == "queued")
            .values(status="failed", last_error="run cancelled")
        )
        await store.set_project_workflow(s, run.project_id, ProjectStatus.paused, run.completed_through)
        await store.emit(
            s,
            RunRef(run_id, run.project_id, user.user_id),
            agent="workflow-engine",
            type="run.cancelled",
            stage=run.current_stage,
            message="You cancelled the run",
        )
    async with db.user_transaction(user) as s:
        refreshed = await s.get(WorkflowRun, run_id)
        assert refreshed is not None
        return refreshed


# ----------------------------------------------------------------------------- rollback (Phase 9)

RollbackTarget = Literal["literature", "gaps", "design", "coding", "analysis", "report"]
_DOWNSTREAM: dict[str, tuple[str, ...]] = {
    "literature": ("gap_sets", "experiments", "experiment_code", "reports"),
    "gaps": ("gap_sets", "experiments", "experiment_code", "reports"),
    "design": ("experiments", "experiment_code", "reports"),
    "coding": ("experiment_code", "reports"),
    "analysis": ("reports",),
    "report": ("reports",),
}


async def rollback(
    db: Database,
    user: AuthenticatedUser,
    project_id: uuid.UUID,
    opts: StartOptions,
    to: RollbackTarget,
) -> WorkflowRun:
    """Roll back to the last approved work before `to` and redo from there.

    Approved artifacts after that point are marked superseded (nothing is deleted; the history and
    audit log stay intact), then a run starts at `to`, so later work is redone from the last approved
    version and can be approved again.
    """
    from app.db.models import GapSet, Report

    async with db.user_transaction(user) as s:
        if await repo.get_project(s, user, project_id) is None:
            raise WorkflowError(404, "Project not found")
        active = await s.scalar(
            select(WorkflowRun.id).where(
                WorkflowRun.project_id == project_id, WorkflowRun.status.in_(ACTIVE_RUN_STATUSES)
            )
        )
        if active is not None:
            raise WorkflowError(409, "Cancel the active run before rolling back.", {"run_id": str(active)})
    tables: dict[str, tuple[Any, str]] = {
        "gap_sets": (GapSet, "selected"),
        "experiments": (Experiment, "approved"),
        "experiment_code": (ExperimentCode, "approved"),
        "reports": (Report, "approved"),
    }
    superseded: dict[str, int] = {}
    async with db.system_transaction(actor_type="user", actor_id=user.user_id) as s:
        for name in _DOWNSTREAM[to]:
            model, status_ = tables[name]
            result = await s.execute(
                update(model)
                .where(model.project_id == project_id, model.status == status_)
                .values(status="superseded")
            )
            superseded[name] = int(getattr(result, "rowcount", 0) or 0)
    start_from: StartFrom = to
    run = await start_run(db, user, project_id, opts, start_from)
    async with db.system_transaction(actor_type="user", actor_id=user.user_id) as s:
        await store.emit(
            s,
            RunRef(run.id, project_id, user.user_id),
            agent="workflow-engine",
            type="run.rolled_back",
            message=f"Rolled back to the last approved work before {to}; later approvals superseded "
            f"({', '.join(f'{n} {k}' for k, n in superseded.items() if n) or 'none'}).",
            payload={"to": to, "superseded": superseded},
        )
    return run
