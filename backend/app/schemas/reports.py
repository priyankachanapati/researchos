"""Response models for research reports (Phase 8)."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.schemas.workflow import ApprovalOut, RuleEvaluationOut


class ReportSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version: int
    status: str
    analysis_id: uuid.UUID | None
    rules_passed: bool
    model: str | None
    created_at: datetime


class ReportOut(ReportSummary):
    project_id: uuid.UUID
    run_id: uuid.UUID | None
    content: dict[str, Any]
    references_list: list[dict[str, Any]]
    revision_feedback: str | None


class ReportDetail(BaseModel):
    report: ReportOut
    numbered: dict[str, str]  # section → prose with numbered citations, as exported
    evaluations: list[RuleEvaluationOut]
    approval: ApprovalOut | None
    provenance: dict[str, Any]
    statistics: dict[str, Any]
