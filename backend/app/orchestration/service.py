"""User-facing workflow operations (used by the API and tests).

Authorization: every operation first reads the target through `user_transaction` (RLS),
so a user can only act on their own projects, runs and approvals. Writes the user may not
make directly (runs, jobs, plans) then happen in a system transaction attributed to the user.
"""

import random
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.agents.planning import ResearchPlanDraft, required_stages
from app.core.auth import AuthenticatedUser
from app.db import repositories as repo
from app.db.models import (
    ACTIVE_RUN_STATUSES,
    Approval,
    ApprovalStatus,
    Job,
    Project,
    ProjectStatus,
    ResearchPlan,
    ResearchStage,
    RunStatus,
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


StartFrom = Literal["auto", "planning", "literature"]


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


async def start_run(
    db: Database,
    user: AuthenticatedUser,
    project_id: uuid.UUID,
    opts: StartOptions,
    start_from: StartFrom = "auto",
) -> WorkflowRun:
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
        approved = await approved_plan_for(s, project_id, question.version)
        if start_from == "literature" and approved is None:
            raise WorkflowError(
                409, "Approve a research plan for the current question before the literature review."
            )
        begin = (
            "literature"
            if (start_from == "literature" or (start_from == "auto" and approved))
            else "planning"
        )
        approved_id = str(approved.id) if (approved is not None and begin == "literature") else None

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
                    "stages": (["planning"] if begin == "planning" else []) + ["literature", "synthesis"],
                    "rules": ["plan.toml v1", "literature.toml v1"],
                },
            )
            s.add(run)
            await s.flush()
            await s.refresh(run)
            await jobs.enqueue(
                s,
                kind="run.start",
                run_id=run.id,
                payload={"start_from": begin, "approved_plan_id": approved_id},
            )
            await store.set_project_workflow(
                s,
                project_id,
                ProjectStatus.active,
                ResearchStage.planning if begin == "planning" else ResearchStage.literature,
            )
            await store.emit(
                s,
                RunRef(run.id, project_id, user.user_id),
                agent="workflow-engine",
                type="run.queued",
                message=f"Research run queued for question v{question.version}"
                + (" (continuing from the approved plan)" if begin == "literature" else ""),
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
) -> Approval:
    feedback = feedback.strip() if feedback else None
    if decision == "request_revision" and not feedback:
        raise WorkflowError(422, "Explain what should change so the agent can revise the plan.")
    if edited_plan is not None and decision != "approve":
        raise WorkflowError(422, "An edited plan can only be submitted with an approval.")

    async with db.user_transaction(user) as s:
        approval = await s.scalar(select(Approval).where(Approval.id == approval_id))
        if approval is None:
            raise WorkflowError(404, "Approval not found")
        if approval.status != ApprovalStatus.pending:
            raise WorkflowError(409, f"This approval was already {approval.status.value.replace('_', ' ')}.")
        plan = await s.get(ResearchPlan, approval.target_id)
        project = await s.get(Project, approval.project_id)
        assert plan is not None and project is not None
        questions = await repo.latest_questions(s, [project.id])
        question_text = questions[project.id].text if project.id in questions else ""

        edited: ResearchPlanDraft | None = None
        edited_evals = []
        if edited_plan is not None:
            try:
                edited = ResearchPlanDraft.model_validate(edited_plan)
            except ValidationError as exc:
                raise WorkflowError(
                    422, "The edited plan is not valid.", exc.errors(include_url=False)
                ) from exc
            ctx = {
                "domain": project.domain,
                "question": question_text,
                "required_stages": required_stages(project.domain),
            }
            edited_evals = rules.evaluate("research_plan", edited, ctx)
            failing = [e.rule.id for e in edited_evals if e.blocking]
        else:
            failing = await store.failing_rules(s, plan.id)

        gate_evals = rules.evaluate(
            "approval_decision",
            approval,
            {"decision": decision, "failing_rules": failing if decision == "approve" else []},
        )
        blocked = [e for e in gate_evals if e.blocking]
        if blocked:
            raise WorkflowError(
                422, blocked[0].explanation, {"rule": blocked[0].rule.id, "failing_rules": failing}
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
        approved_plan_id = plan.id
        if edited is not None:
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
        await jobs.enqueue(
            s,
            kind="run.resume",
            run_id=approval.run_id,
            payload={
                "decision": {
                    "decision": decision,
                    "feedback": feedback,
                    "approval_id": str(approval_id),
                    "approved_plan_id": str(approved_plan_id) if decision == "approve" else None,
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
