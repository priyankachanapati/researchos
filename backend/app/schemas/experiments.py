"""Response models for experiment designs, generated code and sandbox executions (Phase 6)."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.schemas.workflow import ApprovalOut, RuleEvaluationOut


class ExperimentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    run_id: uuid.UUID | None
    gap_id: uuid.UUID | None
    version: int
    status: str
    content: dict[str, Any]
    rules_passed: bool
    revision_feedback: str | None
    model: str | None
    created_at: datetime


class CodeSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version: int
    status: str
    ready: bool
    created_at: datetime


class ExecutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code_id: uuid.UUID
    kind: str
    attempt: int
    status: str
    exit_code: int | None
    stdout_tail: str
    stderr_tail: str
    results: dict[str, Any] | None
    problems: list[str]
    sandbox_id: str | None
    provider: str
    duration_ms: int | None
    timeout_s: int
    created_at: datetime


class ExperimentDetail(BaseModel):
    experiment: ExperimentOut
    gap_title: str | None
    evaluations: list[RuleEvaluationOut]
    approval: ApprovalOut | None
    code: list[CodeSummary]
    latest_execution: ExecutionOut | None


class CodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    experiment_id: uuid.UUID
    version: int
    status: str
    files: list[dict[str, Any]]
    entrypoint: str
    notes: str
    kb_citations: list[dict[str, Any]]
    attempts: list[dict[str, Any]]
    ready: bool
    revision_feedback: str | None
    model: str | None
    created_at: datetime


class CodeDetail(BaseModel):
    code: CodeOut
    evaluations: list[RuleEvaluationOut]
    approval: ApprovalOut | None
    executions: list[ExecutionOut]
