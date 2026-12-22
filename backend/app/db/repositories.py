"""Data access. Every query is explicitly owner-scoped *and* runs under RLS
(see app.db.session.Database.user_transaction) — two independent layers."""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthenticatedUser
from app.db.models import (
    ACTIVE_RUN_STATUSES,
    Approval,
    ApprovalStatus,
    AuditLog,
    Profile,
    Project,
    ProjectStatus,
    ResearchQuestion,
    WorkflowRun,
)


async def ensure_profile(session: AsyncSession, user: AuthenticatedUser) -> Profile:
    stmt = (
        insert(Profile)
        .values(id=user.user_id, email=user.email)
        .on_conflict_do_nothing(index_elements=[Profile.id])
    )
    await session.execute(stmt)
    profile = await session.get(Profile, user.user_id)
    if profile is None:  # pragma: no cover - only possible if RLS is misconfigured
        raise RuntimeError("profile not visible after upsert")
    if user.email and profile.email != user.email:
        profile.email = user.email
        await session.flush()
    return profile


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def list_projects(
    session: AsyncSession,
    user: AuthenticatedUser,
    *,
    limit: int,
    offset: int,
    statuses: Sequence[ProjectStatus] = (),
    query: str | None = None,
) -> tuple[Sequence[Project], int]:
    """Newest first. Returns (page, total matching rows)."""
    conditions = [Project.owner_id == user.user_id]
    if statuses:
        conditions.append(Project.status.in_(list(statuses)))
    if query:
        pattern = f"%{_escape_like(query)}%"
        conditions.append(
            or_(Project.title.ilike(pattern, escape="\\"), Project.description.ilike(pattern, escape="\\"))
        )
    total = await session.scalar(select(func.count()).select_from(Project).where(*conditions))
    stmt = (
        select(Project)
        .where(*conditions)
        .order_by(Project.updated_at.desc(), Project.id)
        .limit(limit)
        .offset(offset)
    )
    return (await session.scalars(stmt)).all(), int(total or 0)


async def project_summary(session: AsyncSession, user: AuthenticatedUser) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(Project.status, func.count())
            .where(Project.owner_id == user.user_id)
            .group_by(Project.status)
        )
    ).all()
    by_status = {s.value: 0 for s in ProjectStatus}
    for status, count in rows:
        by_status[ProjectStatus(status).value] = int(count)
    questions = await session.scalar(
        select(func.count())
        .select_from(ResearchQuestion)
        .join(Project, Project.id == ResearchQuestion.project_id)
        .where(Project.owner_id == user.user_id)
    )
    last_activity = await session.scalar(
        select(func.max(AuditLog.occurred_at)).where(AuditLog.owner_id == user.user_id)
    )
    active_runs = await session.scalar(
        select(func.count())
        .select_from(WorkflowRun)
        .where(WorkflowRun.owner_id == user.user_id, WorkflowRun.status.in_(ACTIVE_RUN_STATUSES))
    )
    pending_approvals = await session.scalar(
        select(func.count())
        .select_from(Approval)
        .where(Approval.owner_id == user.user_id, Approval.status == ApprovalStatus.pending)
    )
    return {
        "active_runs": int(active_runs or 0),
        "pending_approvals": int(pending_approvals or 0),
        "total_projects": sum(by_status.values()),
        "by_status": by_status,
        "research_question_versions": int(questions or 0),
        "last_activity_at": last_activity,
    }


async def list_activity(
    session: AsyncSession, user: AuthenticatedUser, *, limit: int
) -> Sequence[tuple[AuditLog, str | None]]:
    """Audit entries across all of the user's projects, with the project's current title
    (None if the project has since been deleted)."""
    stmt = (
        select(AuditLog, Project.title)
        .outerjoin(Project, Project.id == AuditLog.project_id)
        .where(AuditLog.owner_id == user.user_id)
        .order_by(AuditLog.id.desc())
        .limit(limit)
    )
    return [(row[0], row[1]) for row in (await session.execute(stmt)).all()]


async def get_project(
    session: AsyncSession, user: AuthenticatedUser, project_id: uuid.UUID
) -> Project | None:
    stmt = select(Project).where(Project.id == project_id, Project.owner_id == user.user_id)
    return (await session.scalars(stmt)).one_or_none()


async def latest_questions(
    session: AsyncSession, project_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, ResearchQuestion]:
    if not project_ids:
        return {}
    stmt = (
        select(ResearchQuestion)
        .where(ResearchQuestion.project_id.in_(project_ids))
        .order_by(ResearchQuestion.project_id, ResearchQuestion.version.desc())
        .ext(distinct_on(ResearchQuestion.project_id))
    )
    return {q.project_id: q for q in (await session.scalars(stmt)).all()}


async def create_project(
    session: AsyncSession,
    *,
    title: str,
    description: str | None,
    domain: str,
    research_question: str | None,
) -> tuple[Project, ResearchQuestion | None]:
    project = Project(title=title, description=description, domain=domain)
    session.add(project)
    await session.flush()
    await session.refresh(project)
    question = None
    if research_question:
        question = await add_question(session, project.id, research_question)
    return project, question


async def add_question(session: AsyncSession, project_id: uuid.UUID, text: str) -> ResearchQuestion:
    current = await session.scalar(
        select(func.coalesce(func.max(ResearchQuestion.version), 0)).where(
            ResearchQuestion.project_id == project_id
        )
    )
    question = ResearchQuestion(project_id=project_id, version=int(current or 0) + 1, text=text)
    session.add(question)
    await session.flush()
    await session.refresh(question)
    return question


async def list_questions(session: AsyncSession, project_id: uuid.UUID) -> Sequence[ResearchQuestion]:
    stmt = (
        select(ResearchQuestion)
        .where(ResearchQuestion.project_id == project_id)
        .order_by(ResearchQuestion.version.desc())
    )
    return (await session.scalars(stmt)).all()


async def list_audit(
    session: AsyncSession, user: AuthenticatedUser, project_id: uuid.UUID, *, limit: int
) -> Sequence[AuditLog]:
    stmt = (
        select(AuditLog)
        .where(AuditLog.project_id == project_id, AuditLog.owner_id == user.user_id)
        .order_by(AuditLog.id.desc())
        .limit(limit)
    )
    return (await session.scalars(stmt)).all()
