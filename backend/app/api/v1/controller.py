"""Adaptive Research Controller findings, rollback, and the energy summary (Phase 9). RLS-scoped."""

import uuid
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import DB, CurrentUser
from app.api.v1.workflows import _http
from app.db import repositories as repo
from app.db.models import ControllerFinding
from app.energy.summary import project_summary
from app.orchestration import service
from app.orchestration.service import StartOptions, WorkflowError
from app.schemas.workflow import RunOut

router = APIRouter(tags=["controller"])


class FindingOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    run_id: uuid.UUID | None
    stage: str | None
    kind: str
    severity: str
    code: str
    title: str
    description: str
    evidence: dict[str, Any]
    recommendation: str
    status: str
    approval_id: uuid.UUID | None
    created_at: str

    @classmethod
    def of(cls, f: ControllerFinding) -> "FindingOut":
        return cls(
            id=f.id,
            run_id=f.run_id,
            stage=getattr(f.stage, "value", f.stage),
            kind=f.kind,
            severity=f.severity,
            code=f.code,
            title=f.title,
            description=f.description,
            evidence=f.evidence,
            recommendation=f.recommendation,
            status=f.status,
            approval_id=f.approval_id,
            created_at=f.created_at.isoformat(),
        )


class FindingUpdate(BaseModel):
    status: Literal["open", "dismissed", "addressed"]


class RollbackIn(BaseModel):
    to: service.RollbackTarget


@router.get("/projects/{project_id}/findings", response_model=list[FindingOut])
async def list_findings(project_id: uuid.UUID, user: CurrentUser, db: DB) -> list[FindingOut]:
    async with db.user_transaction(user) as s:
        if await repo.get_project(s, user, project_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
        rows = (
            await s.scalars(
                select(ControllerFinding)
                .where(ControllerFinding.project_id == project_id)
                .order_by(ControllerFinding.created_at.desc())
                .limit(200)
            )
        ).all()
    return [FindingOut.of(f) for f in rows]


@router.patch("/findings/{finding_id}", response_model=FindingOut)
async def update_finding(finding_id: uuid.UUID, body: FindingUpdate, user: CurrentUser, db: DB) -> FindingOut:
    async with db.user_transaction(user) as s:
        f = await s.get(ControllerFinding, finding_id)
        if f is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Finding not found")
        f.status = body.status
        await s.flush()
        await s.refresh(f)
        return FindingOut.of(f)


@router.post("/projects/{project_id}/rollback", response_model=RunOut, status_code=status.HTTP_201_CREATED)
async def rollback(
    project_id: uuid.UUID, body: RollbackIn, request: Request, user: CurrentUser, db: DB
) -> RunOut:
    """Supersede approvals after `to` (nothing is deleted) and start a run there."""
    llm = request.app.state.llm
    opts = StartOptions(agent_model=llm.model if llm else "none", llm_configured=llm is not None)
    try:
        run = await service.rollback(db, user, project_id, opts, body.to)
    except WorkflowError as exc:
        raise _http(exc) from None
    return RunOut.model_validate(run)


@router.get("/projects/{project_id}/energy")
async def energy(project_id: uuid.UUID, request: Request, user: CurrentUser, db: DB) -> dict[str, Any]:
    async with db.user_transaction(user) as s:
        if await repo.get_project(s, user, project_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
        return await project_summary(s, project_id, request.app.state.settings.run_token_budget)


@router.get("/projects/{project_id}/evaluation")
async def evaluation(project_id: uuid.UUID, request: Request, user: CurrentUser, db: DB) -> dict[str, Any]:
    """Traceability, repeatability and efficiency of a project, computed from its record."""
    from app.evaluation.metrics import evaluate_project

    async with db.user_transaction(user) as s:
        if await repo.get_project(s, user, project_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
        return await evaluate_project(s, project_id, request.app.state.settings.run_token_budget)
