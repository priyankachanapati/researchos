import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.db.models import ApprovalGate, ApprovalStatus, ResearchStage, RunStatus, StageStatus


class Capabilities(BaseModel):
    agents_enabled: bool
    agent_model: str | None
    kb_answers_enabled: bool
    sandbox_enabled: bool = False


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    status: RunStatus
    current_stage: ResearchStage | None
    completed_through: ResearchStage | None
    question_version: int
    seed: int
    config: dict[str, Any]
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class StageExecutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    stage: ResearchStage
    attempt: int
    status: StageStatus
    output_type: str | None
    output_id: uuid.UUID | None
    error: str | None
    started_at: datetime
    ended_at: datetime | None


class UsageTotals(BaseModel):
    calls: int
    input_tokens: int
    output_tokens: int
    total_latency_ms: int
    by_model: dict[str, dict[str, int]]


class RunDetail(BaseModel):
    run: RunOut
    stages: list[StageExecutionOut]
    usage: UsageTotals
    pending_approval_id: uuid.UUID | None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: uuid.UUID
    stage: ResearchStage | None
    agent: str
    type: str
    message: str
    payload: dict[str, Any]
    created_at: datetime


class RuleEvaluationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    rule_id: str
    rule_version: int
    passed: bool
    severity: str
    explanation: str
    details: dict[str, Any]
    title: str | None = None


class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    run_id: uuid.UUID | None
    version: int
    content: dict[str, Any]
    status: str
    author_type: str
    author_id: str
    based_on: uuid.UUID | None
    revision_feedback: str | None
    rules_passed: bool
    created_at: datetime


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    project_title: str | None = None
    run_id: uuid.UUID
    gate: ApprovalGate
    target_type: str
    target_id: uuid.UUID
    target_version: int
    status: ApprovalStatus
    summary: dict[str, Any]
    feedback: str | None
    decided_at: datetime | None
    created_at: datetime


class PlanDetail(BaseModel):
    plan: PlanOut
    evaluations: list[RuleEvaluationOut]
    approval: ApprovalOut | None


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject", "request_revision"]
    feedback: Annotated[str, StringConstraints(max_length=4000)] | None = None
    edited_plan: dict[str, Any] | None = Field(
        default=None, description="Researcher-edited plan (approve only)"
    )
    selected_gap_id: uuid.UUID | None = Field(
        default=None, description="Gap chosen at the gap-selection gate (approve only)"
    )


class RuleOut(BaseModel):
    id: str
    version: int
    applies_to: str
    severity: str
    title: str
    description: str
    rationale: str
