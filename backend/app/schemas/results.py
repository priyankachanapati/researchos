"""Response models for results analyses (Phase 7)."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.schemas.experiments import ExecutionOut
from app.schemas.workflow import RuleEvaluationOut


class AnalysisSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version: int
    execution_id: uuid.UUID
    experiment_id: uuid.UUID
    rules_passed: bool
    model: str | None
    created_at: datetime


class AnalysisOut(AnalysisSummary):
    project_id: uuid.UUID
    run_id: uuid.UUID | None
    statistics: dict[str, Any]
    content: dict[str, Any]


class AnalysisDetail(BaseModel):
    analysis: AnalysisOut
    experiment_title: str | None
    experiment_version: int | None
    design: dict[str, Any] | None
    execution: ExecutionOut | None
    evaluations: list[RuleEvaluationOut]
