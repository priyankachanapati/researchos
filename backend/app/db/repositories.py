"""Data access. Every query is explicitly owner-scoped *and* runs under RLS
(see app.db.session.Database.user_transaction) — two independent layers."""

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthenticatedUser
from app.db.models import AuditLog, Profile, Project, ResearchQuestion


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


async def list_projects(
    session: AsyncSession, user: AuthenticatedUser, *, limit: int, offset: int
) -> Sequence[Project]:
    stmt = (
        select(Project)
        .where(Project.owner_id == user.user_id)
        .order_by(Project.created_at.desc(), Project.id)
        .limit(limit)
        .offset(offset)
    )
    return (await session.scalars(stmt)).all()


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
