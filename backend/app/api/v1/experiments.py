"""Experiment designs, generated code and sandbox executions. All reads go through RLS."""

import uuid

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import select

from app.api.deps import DB, CurrentUser
from app.db import repositories as repo
from app.db.models import Approval, Execution, Experiment, ExperimentCode, ResearchGap, RuleEvaluationRow
from app.schemas.experiments import (
    CodeDetail,
    CodeOut,
    CodeSummary,
    ExecutionOut,
    ExperimentDetail,
    ExperimentOut,
)
from app.schemas.workflow import ApprovalOut, RuleEvaluationOut
from app.symbolic.engine import RuleEngine

router = APIRouter(tags=["experiments"])


def _rules(request: Request, rows: list[RuleEvaluationRow]) -> list[RuleEvaluationOut]:
    engine: RuleEngine = request.app.state.rules
    titles = {r.id: r.title for r in engine.rules}
    return [
        RuleEvaluationOut.model_validate(e).model_copy(update={"title": titles.get(e.rule_id)}) for e in rows
    ]


@router.get("/projects/{project_id}/experiments", response_model=list[ExperimentOut])
async def list_experiments(project_id: uuid.UUID, user: CurrentUser, db: DB) -> list[ExperimentOut]:
    async with db.user_transaction(user) as s:
        if await repo.get_project(s, user, project_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
        rows = (
            await s.scalars(
                select(Experiment)
                .where(Experiment.project_id == project_id)
                .order_by(Experiment.version.desc())
            )
        ).all()
    return [ExperimentOut.model_validate(r) for r in rows]


@router.get("/experiments/{experiment_id}", response_model=ExperimentDetail)
async def experiment_detail(
    experiment_id: uuid.UUID, request: Request, user: CurrentUser, db: DB
) -> ExperimentDetail:
    async with db.user_transaction(user) as s:
        exp = await s.get(Experiment, experiment_id)
        if exp is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Experiment not found")
        gap = await s.get(ResearchGap, exp.gap_id) if exp.gap_id else None
        evals = (
            await s.scalars(
                select(RuleEvaluationRow)
                .where(RuleEvaluationRow.target_id == experiment_id)
                .order_by(RuleEvaluationRow.rule_id)
            )
        ).all()
        approval = await s.scalar(
            select(Approval)
            .where(Approval.target_id == experiment_id)
            .order_by(Approval.created_at.desc())
            .limit(1)
        )
        code = (
            await s.scalars(
                select(ExperimentCode)
                .where(ExperimentCode.experiment_id == experiment_id)
                .order_by(ExperimentCode.version.desc())
            )
        ).all()
        latest = await s.scalar(
            select(Execution)
            .where(Execution.code_id.in_([c.id for c in code]), Execution.kind == "full")
            .order_by(Execution.created_at.desc())
            .limit(1)
        )
    return ExperimentDetail(
        experiment=ExperimentOut.model_validate(exp),
        gap_title=gap.title if gap else None,
        evaluations=_rules(request, list(evals)),
        approval=ApprovalOut.model_validate(approval) if approval else None,
        code=[CodeSummary.model_validate(c) for c in code],
        latest_execution=ExecutionOut.model_validate(latest) if latest else None,
    )


@router.get("/experiment-code/{code_id}", response_model=CodeDetail)
async def code_detail(code_id: uuid.UUID, request: Request, user: CurrentUser, db: DB) -> CodeDetail:
    async with db.user_transaction(user) as s:
        code = await s.get(ExperimentCode, code_id)
        if code is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Code not found")
        evals = (
            await s.scalars(
                select(RuleEvaluationRow)
                .where(RuleEvaluationRow.target_id == code_id)
                .order_by(RuleEvaluationRow.rule_id)
            )
        ).all()
        approval = await s.scalar(
            select(Approval)
            .where(Approval.target_id == code_id)
            .order_by(Approval.created_at.desc())
            .limit(1)
        )
        executions = (
            await s.scalars(
                select(Execution).where(Execution.code_id == code_id).order_by(Execution.created_at)
            )
        ).all()
    return CodeDetail(
        code=CodeOut.model_validate(code),
        evaluations=_rules(request, list(evals)),
        approval=ApprovalOut.model_validate(approval) if approval else None,
        executions=[ExecutionOut.model_validate(e) for e in executions],
    )
