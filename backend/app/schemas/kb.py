import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

QueryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{1,40}$")]


class KBSourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    slug: str
    name: str
    framework: str
    repo_url: str
    ref: str
    commit_sha: str | None
    version_label: str
    license: str
    homepage_url: str
    document_count: int
    chunk_count: int
    last_ingested_at: datetime | None


class KBStatus(BaseModel):
    sources: list[KBSourceOut]
    total_chunks: int
    generation_enabled: bool
    answer_model: str | None
    thresholds: dict[str, Any]


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: QueryText
    sources: list[Slug] | None = Field(default=None, max_length=20)
    top_k: int = Field(default=8, ge=1, le=20)


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: QueryText
    sources: list[Slug] | None = Field(default=None, max_length=20)


class PassageOut(BaseModel):
    rank: int
    chunk_id: int
    content: str
    heading_path: str
    has_code: bool
    document_title: str
    url: str
    path: str
    source_slug: str
    source_name: str
    framework: str
    version: str
    license: str
    semantic_rank: int | None
    keyword_rank: int | None
    semantic_similarity: float | None
    keyword_score: float | None
    rrf_score: float
    rerank_logit: float
    relevance: float


class SearchResponse(BaseModel):
    query: str
    passages: list[PassageOut]
    confidence: dict[str, Any]
    candidates_considered: int
    timings_ms: dict[str, int]


class CitationOut(BaseModel):
    passage_rank: int
    cited_text: str
    start_char: int | None
    end_char: int | None
    verified: bool


class SegmentOut(BaseModel):
    text: str
    citations: list[CitationOut]


class AnswerOut(BaseModel):
    segments: list[SegmentOut]


class AskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    query: str
    source_filter: list[str] | None
    status: Literal["answered", "refused", "retrieval_only", "error"]
    refusal_reason: str | None
    answer: AnswerOut | None
    confidence: dict[str, Any]
    passages: list[PassageOut]
    model: str | None
    usage: dict[str, Any] | None
    latency_ms: int | None
    created_at: datetime


class HistoryItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    query: str
    status: str
    confidence_score: float | None
    confidence_label: str | None
    created_at: datetime
