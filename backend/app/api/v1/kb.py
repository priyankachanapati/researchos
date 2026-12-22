"""Software AI/ML knowledge base (primary RAG) endpoints."""

import time
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request, status
from sqlalchemy import func, select

from app.api.deps import DB, CurrentUser
from app.db import repositories as repo
from app.db.models import KBSource, RagQuery
from app.rag.confidence import assess
from app.rag.service import KnowledgeService, elapsed_ms
from app.schemas.kb import (
    AskRequest,
    AskResponse,
    HistoryItem,
    KBSourceOut,
    KBStatus,
    SearchRequest,
    SearchResponse,
)

router = APIRouter(prefix="/kb", tags=["knowledge base"])


def _service(request: Request) -> KnowledgeService:
    svc: KnowledgeService = request.app.state.kb
    return svc


@router.get("/status", response_model=KBStatus)
async def kb_status(request: Request, user: CurrentUser, db: DB) -> KBStatus:
    svc = _service(request)
    async with db.user_transaction(user) as s:
        sources = (await s.scalars(select(KBSource).order_by(KBSource.framework, KBSource.name))).all()
        total = int(await s.scalar(select(func.coalesce(func.sum(KBSource.chunk_count), 0))) or 0)
    settings = request.app.state.settings
    return KBStatus(
        sources=[KBSourceOut.model_validate(x) for x in sources],
        total_chunks=total,
        generation_enabled=svc.generation_enabled,
        answer_model=settings.kb_answer_model if svc.generation_enabled else None,
        thresholds=assess([], svc.thresholds)["thresholds"],
    )


@router.post("/search", response_model=SearchResponse)
async def search(body: SearchRequest, request: Request, user: CurrentUser, db: DB) -> SearchResponse:
    """Retrieval only: hybrid search + rerank, with every score exposed. No LLM call."""
    svc = _service(request)
    async with db.user_transaction(user) as s:
        result = await svc.search(s, body.query, body.sources, body.top_k)
    return SearchResponse(
        query=body.query,
        passages=[p.to_dict() for p in result.passages],
        confidence=assess(result.passages, svc.thresholds),
        candidates_considered=result.candidates_considered,
        timings_ms=result.timings_ms,
    )


@router.post("/ask", response_model=AskResponse, status_code=status.HTTP_201_CREATED)
async def ask(body: AskRequest, request: Request, user: CurrentUser, db: DB) -> AskResponse:
    """Grounded answer with validated citations, or a refusal when evidence is insufficient."""
    svc = _service(request)
    started = time.perf_counter()
    async with db.user_transaction(user) as s:  # short transaction: retrieval only
        await repo.ensure_profile(s, user)
        retrieval = await svc.search(s, body.query, body.sources, 8)

    outcome = await svc.answer(body.query, retrieval)  # LLM call happens outside any DB transaction
    gen = outcome.generation
    usage: dict[str, Any] = {"timings_ms": {**retrieval.timings_ms, "total": elapsed_ms(started)}}
    if gen is not None:
        usage.update(gen.usage)
        usage["timings_ms"]["generation"] = gen.latency_ms

    async with db.user_transaction(user) as s:
        row = RagQuery(
            query=body.query,
            source_filter=body.sources,
            status=outcome.status,
            refusal_reason=outcome.refusal_reason,
            answer=gen.to_answer_json() if gen is not None and outcome.status == "answered" else None,
            confidence=outcome.confidence,
            passages=[p.to_dict() for p in retrieval.passages],
            model=gen.model if gen is not None else None,
            usage=usage,
            latency_ms=elapsed_ms(started),
        )
        s.add(row)
        await s.flush()
        await s.refresh(row)
    return AskResponse.model_validate(row)


@router.get("/history", response_model=list[HistoryItem])
async def history(
    user: CurrentUser, db: DB, limit: Annotated[int, Query(ge=1, le=100)] = 30
) -> list[HistoryItem]:
    async with db.user_transaction(user) as s:
        rows = (
            await s.scalars(
                select(RagQuery)
                .where(RagQuery.owner_id == user.user_id)
                .order_by(RagQuery.created_at.desc())
                .limit(limit)
            )
        ).all()
    return [
        HistoryItem(
            id=r.id,
            query=r.query,
            status=r.status,
            confidence_score=r.confidence.get("score"),
            confidence_label=r.confidence.get("label"),
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.get("/history/{query_id}", response_model=AskResponse)
async def history_item(query_id: uuid.UUID, user: CurrentUser, db: DB) -> AskResponse:
    async with db.user_transaction(user) as s:
        row = await s.scalar(
            select(RagQuery).where(RagQuery.id == query_id, RagQuery.owner_id == user.user_id)
        )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Question not found")
    return AskResponse.model_validate(row)
