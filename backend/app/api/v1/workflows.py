"""Agent workflow endpoints: runs, live events, plans, approvals and the rule catalogue."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, status
from sqlalchemy import func, select

from app.api.deps import DB, CurrentUser, ExpensiveUser
from app.db import repositories as repo
from app.db.models import (
    AgentEvent,
    Approval,
    ApprovalStatus,
    LLMCall,
    Project,
    ResearchPlan,
    RuleEvaluationRow,
    StageExecution,
    WorkflowRun,
)
from app.orchestration import service
from app.orchestration.service import StartOptions, WorkflowError
from app.schemas.literature import StartRunIn
from app.schemas.workflow import (
    ApprovalOut,
    Capabilities,
    DecisionIn,
    EventOut,
    PlanDetail,
    PlanOut,
    RuleEvaluationOut,
    RuleOut,
    RunDetail,
    RunOut,
    StageExecutionOut,
    UsageTotals,
)
from app.symbolic.engine import RuleEngine

router = APIRouter(tags=["workflows"])


def _rules(request: Request) -> RuleEngine:
    engine: RuleEngine = request.app.state.rules
    return engine


def start_options(request: Request) -> StartOptions:
    llm, settings = request.app.state.llm, request.app.state.settings
    return StartOptions(
        agent_model=llm.model if llm else "none",
        llm_configured=llm is not None,
        agents_enabled=settings.agents_enabled,
        max_active_runs_per_user=settings.max_active_runs_per_user,
        max_runs_per_user_per_day=settings.max_runs_per_user_per_day,
        max_tokens_per_user_per_day=settings.max_tokens_per_user_per_day,
    )


def _http(exc: WorkflowError) -> HTTPException:
    detail = exc.message if exc.details is None else {"message": exc.message, "details": exc.details}
    return HTTPException(exc.status_code, detail)


@router.get("/system/capabilities", response_model=Capabilities)
async def capabilities(request: Request, user: CurrentUser) -> Capabilities:
    llm = request.app.state.llm
    return Capabilities(
        agents_enabled=llm is not None,
        agent_model=llm.model if llm else None,
        kb_answers_enabled=request.app.state.kb.generation_enabled,
        sandbox_enabled=request.app.state.settings.e2b_api_key is not None,
    )


@router.get("/rules", response_model=list[RuleOut])
async def rule_catalogue(request: Request, user: CurrentUser) -> list[RuleOut]:
    return [RuleOut(**r.to_dict()) for r in _rules(request).rules]


# ----------------------------------------------------------------------------- runs


@router.post("/projects/{project_id}/runs", response_model=RunOut, status_code=status.HTTP_201_CREATED)
async def start_run(
    project_id: uuid.UUID, request: Request, user: ExpensiveUser, db: DB, body: StartRunIn | None = None
) -> RunOut:
    """Start a run. `start_from` "auto" continues from the approved plan when one exists for the
    current question version; otherwise planning starts."""
    opts = start_options(request)
    try:
        run = await service.start_run(db, user, project_id, opts, (body or StartRunIn()).start_from)
    except WorkflowError as exc:
        raise _http(exc) from None
    return RunOut.model_validate(run)


@router.get("/projects/{project_id}/runs", response_model=list[RunOut])
async def list_runs(project_id: uuid.UUID, user: CurrentUser, db: DB) -> list[RunOut]:
    async with db.user_transaction(user) as s:
        if await repo.get_project(s, user, project_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
        rows = (
            await s.scalars(
                select(WorkflowRun)
                .where(WorkflowRun.project_id == project_id)
                .order_by(WorkflowRun.created_at.desc())
            )
        ).all()
    return [RunOut.model_validate(r) for r in rows]


@router.get("/runs/{run_id}", response_model=RunDetail)
async def run_detail(run_id: uuid.UUID, user: CurrentUser, db: DB) -> RunDetail:
    async with db.user_transaction(user) as s:
        run = await s.get(WorkflowRun, run_id)
        if run is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
        stages = (
            await s.scalars(
                select(StageExecution)
                .where(StageExecution.run_id == run_id)
                .order_by(StageExecution.started_at)
            )
        ).all()
        usage_rows = (
            await s.execute(
                select(
                    LLMCall.model,
                    func.count(),
                    func.coalesce(func.sum(LLMCall.input_tokens), 0),
                    func.coalesce(func.sum(LLMCall.output_tokens), 0),
                    func.coalesce(func.sum(LLMCall.latency_ms), 0),
                )
                .where(LLMCall.run_id == run_id)
                .group_by(LLMCall.model)
            )
        ).all()
        pending = await s.scalar(
            select(Approval.id).where(Approval.run_id == run_id, Approval.status == ApprovalStatus.pending)
        )
    by_model = {
        m: {"calls": int(c), "input_tokens": int(i), "output_tokens": int(o), "latency_ms": int(lat)}
        for m, c, i, o, lat in usage_rows
    }
    usage = UsageTotals(
        calls=sum(v["calls"] for v in by_model.values()),
        input_tokens=sum(v["input_tokens"] for v in by_model.values()),
        output_tokens=sum(v["output_tokens"] for v in by_model.values()),
        total_latency_ms=sum(v["latency_ms"] for v in by_model.values()),
        by_model=by_model,
    )
    return RunDetail(
        run=RunOut.model_validate(run),
        stages=[StageExecutionOut.model_validate(x) for x in stages],
        usage=usage,
        pending_approval_id=pending,
    )


@router.post("/runs/{run_id}/cancel", response_model=RunOut)
async def cancel(run_id: uuid.UUID, user: CurrentUser, db: DB) -> RunOut:
    try:
        run = await service.cancel_run(db, user, run_id)
    except WorkflowError as exc:
        raise _http(exc) from None
    return RunOut.model_validate(run)


@router.get("/runs/{run_id}/events", response_model=list[EventOut])
async def run_events(
    run_id: uuid.UUID,
    user: CurrentUser,
    db: DB,
    after_id: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[EventOut]:
    """Incremental event stream: poll with the last id seen (`after_id`)."""
    async with db.user_transaction(user) as s:
        if await s.get(WorkflowRun, run_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
        rows = (
            await s.scalars(
                select(AgentEvent)
                .where(AgentEvent.run_id == run_id, AgentEvent.id > after_id)
                .order_by(AgentEvent.id)
                .limit(limit)
            )
        ).all()
    return [EventOut.model_validate(e) for e in rows]


# ----------------------------------------------------------------------------- plans


@router.get("/projects/{project_id}/plans", response_model=list[PlanOut])
async def list_plans(project_id: uuid.UUID, user: CurrentUser, db: DB) -> list[PlanOut]:
    async with db.user_transaction(user) as s:
        if await repo.get_project(s, user, project_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
        rows = (
            await s.scalars(
                select(ResearchPlan)
                .where(ResearchPlan.project_id == project_id)
                .order_by(ResearchPlan.version.desc())
            )
        ).all()
    return [PlanOut.model_validate(p) for p in rows]


@router.get("/plans/{plan_id}", response_model=PlanDetail)
async def plan_detail(plan_id: uuid.UUID, request: Request, user: CurrentUser, db: DB) -> PlanDetail:
    titles = {r.id: r.title for r in _rules(request).rules}
    async with db.user_transaction(user) as s:
        plan = await s.get(ResearchPlan, plan_id)
        if plan is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Plan not found")
        evals = (
            await s.scalars(
                select(RuleEvaluationRow)
                .where(
                    RuleEvaluationRow.target_type == "research_plan", RuleEvaluationRow.target_id == plan_id
                )
                .order_by(RuleEvaluationRow.rule_id)
            )
        ).all()
        approval = await s.scalar(
            select(Approval)
            .where(Approval.target_id == plan_id)
            .order_by(Approval.created_at.desc())
            .limit(1)
        )
    return PlanDetail(
        plan=PlanOut.model_validate(plan),
        evaluations=[
            RuleEvaluationOut.model_validate(e).model_copy(update={"title": titles.get(e.rule_id)})
            for e in evals
        ],
        approval=ApprovalOut.model_validate(approval) if approval else None,
    )


# ----------------------------------------------------------------------------- approvals


@router.get("/approvals", response_model=list[ApprovalOut])
async def list_approvals(
    user: CurrentUser,
    db: DB,
    state: Annotated[Literal["pending", "decided", "all"], Query(alias="status")] = "pending",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ApprovalOut]:
    async with db.user_transaction(user) as s:
        stmt = (
            select(Approval, Project.title)
            .join(Project, Project.id == Approval.project_id)
            .where(Approval.owner_id == user.user_id)
            .order_by(Approval.created_at.desc())
            .limit(limit)
        )
        if state == "pending":
            stmt = stmt.where(Approval.status == ApprovalStatus.pending)
        elif state == "decided":
            stmt = stmt.where(Approval.status != ApprovalStatus.pending)
        rows = (await s.execute(stmt)).all()
    return [ApprovalOut.model_validate(a).model_copy(update={"project_title": t}) for a, t in rows]


@router.post("/approvals/{approval_id}/decision", response_model=ApprovalOut)
async def decide(
    approval_id: uuid.UUID, body: DecisionIn, request: Request, user: CurrentUser, db: DB
) -> ApprovalOut:
    try:
        approval = await service.decide(
            db,
            user,
            _rules(request),
            approval_id,
            decision=body.decision,
            feedback=body.feedback,
            edited_plan=body.edited_plan,
            selected_gap_id=body.selected_gap_id,
        )
    except WorkflowError as exc:
        raise _http(exc) from None
    return ApprovalOut.model_validate(approval)
