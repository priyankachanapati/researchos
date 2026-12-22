import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.db.models import ProjectDomain, ProjectStatus, ResearchStage

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]
QuestionText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)]


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title
    description: Description | None = None
    domain: ProjectDomain = ProjectDomain.ai_ml
    research_question: QuestionText | None = None


class ProjectUpdate(BaseModel):
    """Fields a researcher may change directly. `current_stage` is owned by the workflow engine."""

    model_config = ConfigDict(extra="forbid")

    title: Title | None = None
    description: Description | None = None
    status: ProjectStatus | None = None


class ResearchQuestionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: QuestionText


class ResearchQuestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version: int
    text: str
    created_at: datetime


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    description: str | None
    domain: ProjectDomain
    status: ProjectStatus
    current_stage: ResearchStage | None
    created_at: datetime
    updated_at: datetime
    research_question: ResearchQuestionOut | None = None


class ProjectList(BaseModel):
    items: list[ProjectOut]
    total: int
    limit: int
    offset: int


class AuditEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    occurred_at: datetime
    actor_type: str
    actor_id: str
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    diff: dict[str, Any] = Field(default_factory=dict)


class ActivityEntryOut(AuditEntryOut):
    project_id: uuid.UUID | None
    project_title: str | None = None  # None when the project has since been deleted


class DashboardSummary(BaseModel):
    total_projects: int
    active_runs: int
    pending_approvals: int
    by_status: dict[ProjectStatus, int]
    research_question_versions: int
    last_activity_at: datetime | None
