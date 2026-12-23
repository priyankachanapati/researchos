"""Response models for the literature review and synthesis endpoints (Phase 4)."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.workflow import ApprovalOut, RuleEvaluationOut


class PaperOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    authors: list[dict[str, Any]]
    year: int | None
    venue: str | None
    doi: str | None
    arxiv_id: str | None
    url: str | None
    open_access: bool
    license: str | None
    citation_count: int | None
    sources: list[str]
    metadata_verified: bool
    verification: dict[str, Any]
    fulltext_status: str
    page_count: int | None


class AnalysisOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str
    methodology: str | None
    findings: list[dict[str, Any]]
    limitations: list[dict[str, Any]]
    conclusions: str | None
    relevance_note: str | None
    based_on: str
    model: str | None
    error: str | None


class ProjectPaperOut(BaseModel):
    paper: PaperOut
    relevance: float
    rank: int
    included: bool
    inclusion_reason: str
    found_by: list[dict[str, Any]]
    analysis: AnalysisOut | None = None


class SearchLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source: str
    query: str
    status: str
    result_count: int
    error: str | None
    latency_ms: int | None


class LiteratureReview(BaseModel):
    run_id: uuid.UUID | None
    papers: list[ProjectPaperOut]
    searches: list[SearchLogOut]
    evaluations: list[RuleEvaluationOut]


class AbstractOut(BaseModel):
    abstract: str | None


class EvidenceOut(BaseModel):
    id: uuid.UUID
    paper_id: uuid.UUID
    paper_title: str
    paper_ref: str
    kind: str
    quote: str
    page: int | None
    verified: bool
    url: str | None


class ClaimEvidenceOut(EvidenceOut):
    stance: Literal["supports", "contradicts"]


class ClaimOut(BaseModel):
    id: uuid.UUID
    position: int
    text: str
    claim_type: str
    proposed_type: str
    sub_question_ids: list[str]
    evidence: list[ClaimEvidenceOut]


class SynthesisOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    run_id: uuid.UUID | None
    version: int
    content: dict[str, Any]
    rules_passed: bool
    model: str | None
    created_at: datetime


class SynthesisDetail(BaseModel):
    synthesis: SynthesisOut
    claims: list[ClaimOut]
    evaluations: list[RuleEvaluationOut]


class EvidenceSearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=3, max_length=500)
    top_k: int = Field(default=8, ge=1, le=20)


class EvidencePassage(BaseModel):
    chunk_id: int
    paper_id: uuid.UUID
    paper_title: str
    paper_ref: str
    section: str
    page: int | None
    content: str
    url: str | None
    semantic_similarity: float | None
    keyword_rank: int | None
    rrf_score: float


class StartRunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_from: Literal[
        "auto", "planning", "literature", "gaps", "design", "coding", "analysis", "report"
    ] = "auto"


# ----------------------------------------------------------------------------- gaps (Phase 5)


class GapEvidenceOut(EvidenceOut):
    role: Literal["supports", "counter"]
    author_stated: bool


class GapOut(BaseModel):
    id: uuid.UUID
    position: int
    title: str
    description: str
    rationale: str
    gap_type: Literal["author_reported", "inferred", "candidate", "no_prior_work_found"]
    proposed_type: str
    type_reason: str
    sub_question_ids: list[str]
    recency: dict[str, Any]
    novelty_search: dict[str, Any]
    addressed_by: int
    evidence: list[GapEvidenceOut]
    evaluations: list[RuleEvaluationOut]


class GapSetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    run_id: uuid.UUID | None
    synthesis_id: uuid.UUID | None
    version: int
    status: str
    selected_gap_id: uuid.UUID | None
    revision_feedback: str | None
    content: dict[str, Any]
    rules_passed: bool
    model: str | None
    created_at: datetime


class GapSetDetail(BaseModel):
    gap_set: GapSetOut
    gaps: list[GapOut]
    evaluations: list[RuleEvaluationOut]
    approval: ApprovalOut | None = None
