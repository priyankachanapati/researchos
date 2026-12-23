"""Results analyses: statistics, interpretation and their rule checks. All reads go through RLS."""

import uuid

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import select

from app.api.deps import DB, CurrentUser
from app.api.v1.experiments import _rules
from app.db import repositories as repo
from app.db.models import Execution, Experiment, ResultAnalysis, RuleEvaluationRow
from app.schemas.experiments import ExecutionOut
from app.schemas.results import AnalysisDetail, AnalysisOut, AnalysisSummary

router = APIRouter(tags=["results"])


@router.get("/projects/{project_id}/analyses", response_model=list[AnalysisSummary])
async def list_analyses(project_id: uuid.UUID, user: CurrentUser, db: DB) -> list[AnalysisSummary]:
    async with db.user_transaction(user) as s:
        if await repo.get_project(s, user, project_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
        rows = (
            await s.scalars(
                select(ResultAnalysis)
                .where(ResultAnalysis.project_id == project_id)
                .order_by(ResultAnalysis.version.desc())
            )
        ).all()
    return [AnalysisSummary.model_validate(r) for r in rows]


@router.get("/analyses/{analysis_id}", response_model=AnalysisDetail)
async def analysis_detail(
    analysis_id: uuid.UUID, request: Request, user: CurrentUser, db: DB
) -> AnalysisDetail:
    async with db.user_transaction(user) as s:
        row = await s.get(ResultAnalysis, analysis_id)
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Analysis not found")
        exp = await s.get(Experiment, row.experiment_id)
        execution = await s.get(Execution, row.execution_id)
        evals = (
            await s.scalars(
                select(RuleEvaluationRow)
                .where(RuleEvaluationRow.target_id == analysis_id)
                .order_by(RuleEvaluationRow.rule_id)
            )
        ).all()
    return AnalysisDetail(
        analysis=AnalysisOut.model_validate(row),
        experiment_title=(exp.content or {}).get("title") if exp else None,
        experiment_version=exp.version if exp else None,
        design=exp.content if exp else None,
        execution=ExecutionOut.model_validate(execution) if execution else None,
        evaluations=_rules(request, list(evals)),
    )
