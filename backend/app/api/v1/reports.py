"""Research reports: drafts, the final-review gate's target, and PDF/DOCX export. Reads use RLS."""

import asyncio
import re
import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import select

from app.agents.report import SECTIONS
from app.api.deps import DB, CurrentUser, ExpensiveUser
from app.api.v1.experiments import _rules
from app.db import repositories as repo
from app.db.models import Approval, Project, Report, RuleEvaluationRow
from app.reports.document import build_blocks, render_docx, render_pdf
from app.reports.references import number_citations
from app.schemas.reports import ReportDetail, ReportOut, ReportSummary
from app.schemas.workflow import ApprovalOut

router = APIRouter(tags=["reports"])

MEDIA = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


@router.get("/projects/{project_id}/reports", response_model=list[ReportSummary])
async def list_reports(project_id: uuid.UUID, user: CurrentUser, db: DB) -> list[ReportSummary]:
    async with db.user_transaction(user) as s:
        if await repo.get_project(s, user, project_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
        rows = (
            await s.scalars(
                select(Report).where(Report.project_id == project_id).order_by(Report.version.desc())
            )
        ).all()
    return [ReportSummary.model_validate(r) for r in rows]


@router.get("/reports/{report_id}", response_model=ReportDetail)
async def report_detail(report_id: uuid.UUID, request: Request, user: CurrentUser, db: DB) -> ReportDetail:
    async with db.user_transaction(user) as s:
        row = await s.get(Report, report_id)
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
        evals = (
            await s.scalars(
                select(RuleEvaluationRow)
                .where(RuleEvaluationRow.target_id == report_id)
                .order_by(RuleEvaluationRow.rule_id)
            )
        ).all()
        approval = await s.scalar(
            select(Approval)
            .where(Approval.target_id == report_id)
            .order_by(Approval.created_at.desc())
            .limit(1)
        )
    numbers = {r["key"]: r["number"] for r in row.references_list}
    ctx = row.context
    return ReportDetail(
        report=ReportOut.model_validate(row),
        numbered={name: number_citations(row.content.get(name, ""), numbers) for name, _ in SECTIONS},
        evaluations=_rules(request, list(evals)),
        approval=ApprovalOut.model_validate(approval) if approval else None,
        provenance={
            "question": ctx.get("question"),
            "papers": len(ctx.get("papers", {})),
            "databases": ctx.get("databases", []),
            "design_version": ctx.get("design_version"),
            "design_title": (ctx.get("design") or {}).get("title"),
            "code_version": (ctx.get("code") or {}).get("version"),
            "execution": ctx.get("execution"),
            "analysis_version": (ctx.get("analysis") or {}).get("version"),
            "run_seed": ctx.get("run_seed"),
        },
        statistics=(ctx.get("analysis") or {}).get("statistics", {}),
    )


@router.get("/reports/{report_id}/export")
async def export_report(
    report_id: uuid.UUID, user: ExpensiveUser, db: DB, format: Literal["pdf", "docx"] = "pdf"
) -> Response:
    async with db.user_transaction(user) as s:
        row = await s.get(Report, report_id)
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
        project = await s.get(Project, row.project_id)
    data = {
        "content": row.content,
        "references_list": row.references_list,
        "context": row.context,
        "version": row.version,
        "status": row.status,
        "created_at": row.created_at,
        "model": row.model,
        "project_title": project.title if project else "",
    }
    blocks = await asyncio.to_thread(build_blocks, data)
    body = await asyncio.to_thread(render_pdf if format == "pdf" else render_docx, blocks)
    slug = (
        re.sub(r"[^a-z0-9]+", "-", (project.title if project else "report").lower()).strip("-")[:60]
        or "report"
    )
    return Response(
        content=body,
        media_type=MEDIA[format],
        headers={
            "Content-Disposition": f'attachment; filename="{slug}-report-v{row.version}.{format}"',
            "Cache-Control": "no-store",
        },
    )
