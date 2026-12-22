"""Persistence helpers used by the workflow graph and the worker.

All functions take an AsyncSession opened with `Database.system_transaction(actor_type="agent",
actor_id=<agent>)`, so audit rows attribute every change to the agent that made it.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    AgentEvent,
    Approval,
    ApprovalGate,
    ApprovalStatus,
    LLMCall,
    Project,
    ProjectStatus,
    ResearchPlan,
    ResearchQuestion,
    ResearchStage,
    RuleEvaluationRow,
    StageExecution,
    StageStatus,
    WorkflowRun,
)
from app.db.session import Database
from app.llm.client import CallRecord, Meter
from app.symbolic.engine import Evaluation


@dataclass(frozen=True)
class RunRef:
    run_id: uuid.UUID
    project_id: uuid.UUID
    owner_id: str


def now() -> datetime:
    return datetime.now(UTC)


async def emit(
    s: AsyncSession,
    ref: RunRef,
    *,
    agent: str,
    type: str,
    message: str,
    stage: ResearchStage | None = None,
    payload: dict[str, Any] | None = None,
) -> None:
    s.add(
        AgentEvent(
            run_id=ref.run_id,
            project_id=ref.project_id,
            owner_id=ref.owner_id,
            stage=stage,
            agent=agent,
            type=type,
            message=message,
            payload=payload or {},
        )
    )
    await s.flush()


async def load_run(s: AsyncSession, run_id: uuid.UUID) -> WorkflowRun | None:
    return await s.get(WorkflowRun, run_id)


async def set_run(s: AsyncSession, run_id: uuid.UUID, **values: Any) -> None:
    await s.execute(update(WorkflowRun).where(WorkflowRun.id == run_id).values(**values))


async def set_project_workflow(
    s: AsyncSession, project_id: uuid.UUID, status: ProjectStatus, stage: ResearchStage | None
) -> None:
    await s.execute(
        update(Project).where(Project.id == project_id).values(status=status, current_stage=stage)
    )


async def project_context(s: AsyncSession, project_id: uuid.UUID) -> tuple[Project, ResearchQuestion | None]:
    project = await s.get(Project, project_id)
    if project is None:
        raise LookupError(f"project {project_id} not found")
    question = await s.scalar(
        select(ResearchQuestion)
        .where(ResearchQuestion.project_id == project_id)
        .order_by(ResearchQuestion.version.desc())
        .limit(1)
    )
    return project, question


async def start_stage(s: AsyncSession, ref: RunRef, stage: ResearchStage) -> StageExecution:
    attempt = int(
        await s.scalar(
            select(func.count()).where(StageExecution.run_id == ref.run_id, StageExecution.stage == stage)
        )
        or 0
    )
    row = StageExecution(
        run_id=ref.run_id, project_id=ref.project_id, owner_id=ref.owner_id, stage=stage, attempt=attempt + 1
    )
    s.add(row)
    await s.flush()
    await s.refresh(row)
    return row


async def finish_stage(
    s: AsyncSession,
    stage_execution_id: uuid.UUID,
    status: StageStatus,
    *,
    output_type: str | None = None,
    output_id: uuid.UUID | None = None,
    error: str | None = None,
) -> None:
    values: dict[str, Any] = {"status": status, "error": error}
    if output_type is not None:
        values.update(output_type=output_type, output_id=output_id)
    if status in (StageStatus.succeeded, StageStatus.failed, StageStatus.superseded):
        values["ended_at"] = now()
    await s.execute(update(StageExecution).where(StageExecution.id == stage_execution_id).values(**values))


async def save_plan(
    s: AsyncSession,
    ref: RunRef,
    *,
    content: dict[str, Any],
    rules_passed: bool,
    author_type: str,
    author_id: str,
    based_on: uuid.UUID | None,
    revision_feedback: str | None,
    status: str = "pending_approval",
) -> ResearchPlan:
    version = (
        int(
            await s.scalar(
                select(func.coalesce(func.max(ResearchPlan.version), 0)).where(
                    ResearchPlan.project_id == ref.project_id
                )
            )
            or 0
        )
        + 1
    )
    plan = ResearchPlan(
        project_id=ref.project_id,
        run_id=ref.run_id,
        version=version,
        content=content,
        status=status,
        author_type=author_type,
        author_id=author_id,
        based_on=based_on,
        revision_feedback=revision_feedback,
        rules_passed=rules_passed,
    )
    s.add(plan)
    await s.flush()
    await s.refresh(plan)
    return plan


async def save_evaluations(
    s: AsyncSession,
    ref: RunRef,
    *,
    stage_execution_id: uuid.UUID | None,
    target_type: str,
    target_id: uuid.UUID,
    evaluations: list[Evaluation],
) -> None:
    for e in evaluations:
        s.add(
            RuleEvaluationRow(
                run_id=ref.run_id,
                stage_execution_id=stage_execution_id,
                project_id=ref.project_id,
                owner_id=ref.owner_id,
                rule_id=e.rule.id,
                rule_version=e.rule.version,
                target_type=target_type,
                target_id=target_id,
                passed=e.passed,
                severity=e.rule.severity,
                explanation=e.explanation,
                details=dict(e.details),
            )
        )
    await s.flush()


async def failing_rules(s: AsyncSession, target_id: uuid.UUID) -> list[str]:
    rows = await s.scalars(
        select(RuleEvaluationRow.rule_id).where(
            RuleEvaluationRow.target_id == target_id,
            RuleEvaluationRow.passed.is_(False),
            RuleEvaluationRow.severity == "error",
        )
    )
    return sorted(set(rows.all()))


async def get_or_create_approval(
    s: AsyncSession,
    ref: RunRef,
    *,
    gate: ApprovalGate,
    target_type: str,
    target_id: uuid.UUID,
    target_version: int,
    summary: dict[str, Any],
) -> tuple[Approval, bool]:
    """Idempotent: LangGraph re-executes a node from its start when it resumes after interrupt()."""
    stmt = (
        insert(Approval)
        .values(
            project_id=ref.project_id,
            run_id=ref.run_id,
            owner_id=ref.owner_id,
            gate=gate,
            target_type=target_type,
            target_id=target_id,
            target_version=target_version,
            summary=summary,
        )
        .on_conflict_do_nothing(index_elements=["run_id", "gate", "target_id"])
        .returning(Approval.id)
    )
    created_id = await s.scalar(stmt)
    approval = await s.scalar(
        select(Approval).where(
            Approval.run_id == ref.run_id, Approval.gate == gate, Approval.target_id == target_id
        )
    )
    assert approval is not None
    return approval, created_id is not None


async def cancel_pending_approvals(s: AsyncSession, run_id: uuid.UUID) -> None:
    await s.execute(
        update(Approval)
        .where(Approval.run_id == run_id, Approval.status == ApprovalStatus.pending)
        .values(status=ApprovalStatus.cancelled, decided_at=now())
    )


def make_meter(
    db: Database, ref: RunRef, stage_execution_id: uuid.UUID | None, stage: ResearchStage
) -> Meter:
    """Persists each LLM call (own short transaction, so it survives a later failure)."""

    async def meter(rec: CallRecord) -> None:
        async with db.system_transaction(actor_type="agent", actor_id=rec.agent) as s:
            s.add(
                LLMCall(
                    run_id=ref.run_id,
                    stage_execution_id=stage_execution_id,
                    project_id=ref.project_id,
                    owner_id=ref.owner_id,
                    agent=rec.agent,
                    purpose=rec.purpose,
                    provider=rec.provider,
                    model=rec.model,
                    prompt_hash=rec.prompt_hash,
                    input_tokens=rec.input_tokens,
                    output_tokens=rec.output_tokens,
                    cache_read_tokens=rec.cache_read_tokens,
                    cache_creation_tokens=rec.cache_creation_tokens,
                    latency_ms=rec.latency_ms,
                    status=rec.status,
                    request_id=rec.request_id,
                    error=rec.error,
                )
            )
            tokens = (rec.input_tokens or 0) + (rec.output_tokens or 0)
            await emit(
                s,
                ref,
                agent=rec.agent,
                type="llm.call",
                stage=stage,
                message=f"{rec.provider}/{rec.model} · {rec.purpose.replace('_', ' ')} · {rec.status}"
                + (f" · {tokens:,} tokens" if tokens else "")
                + (f" · {rec.error.split(':', 1)[0]}" if rec.error else "")
                + f" · {rec.latency_ms / 1000:.1f} s",
                payload={
                    "provider": rec.provider,
                    "model": rec.model,
                    "status": rec.status,
                    "error": rec.error,
                    "input_tokens": rec.input_tokens,
                    "output_tokens": rec.output_tokens,
                    "latency_ms": rec.latency_ms,
                },
            )

    return meter
