import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.api.deps import DB, CurrentUser
from app.db import repositories as repo
from app.db.models import Project, ProjectStatus, ResearchQuestion
from app.schemas.projects import (
    AuditEntryOut,
    ProjectCreate,
    ProjectList,
    ProjectOut,
    ProjectUpdate,
    ResearchQuestionCreate,
    ResearchQuestionOut,
)

router = APIRouter(prefix="/projects", tags=["projects"])

# `active` and `completed` are set by the workflow engine (Phase 3+), not by hand.
USER_SETTABLE_STATUSES = {ProjectStatus.draft, ProjectStatus.paused, ProjectStatus.archived}

_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")


def _to_out(project: Project, question: ResearchQuestion | None) -> ProjectOut:
    out = ProjectOut.model_validate(project)
    out.research_question = ResearchQuestionOut.model_validate(question) if question else None
    return out


@router.get("", response_model=ProjectList)
async def list_projects(
    user: CurrentUser,
    db: DB,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    status_filter: Annotated[list[ProjectStatus] | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> ProjectList:
    """Newest-updated first. Filter with repeated `status=` params and a `q` text search."""
    query = q.strip() if q else None
    async with db.user_transaction(user) as s:
        projects, total = await repo.list_projects(
            s, user, limit=limit, offset=offset, statuses=status_filter or (), query=query or None
        )
        questions = await repo.latest_questions(s, [p.id for p in projects])
    return ProjectList(
        items=[_to_out(p, questions.get(p.id)) for p in projects], total=total, limit=limit, offset=offset
    )


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(body: ProjectCreate, user: CurrentUser, db: DB) -> ProjectOut:
    async with db.user_transaction(user) as s:
        await repo.ensure_profile(s, user)
        project, question = await repo.create_project(
            s,
            title=body.title,
            description=body.description,
            domain=body.domain.value,
            research_question=body.research_question,
        )
    return _to_out(project, question)


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(project_id: uuid.UUID, user: CurrentUser, db: DB) -> ProjectOut:
    async with db.user_transaction(user) as s:
        project = await repo.get_project(s, user, project_id)
        if project is None:
            raise _NOT_FOUND
        questions = await repo.latest_questions(s, [project.id])
    return _to_out(project, questions.get(project.id))


@router.patch("/{project_id}", response_model=ProjectOut)
async def update_project(project_id: uuid.UUID, body: ProjectUpdate, user: CurrentUser, db: DB) -> ProjectOut:
    changes = body.model_dump(exclude_unset=True)
    if "status" in changes and changes["status"] not in USER_SETTABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="status can only be set to draft, paused or archived",
        )
    if "title" in changes and changes["title"] is None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="title cannot be null")
    async with db.user_transaction(user) as s:
        project = await repo.get_project(s, user, project_id)
        if project is None:
            raise _NOT_FOUND
        for field, value in changes.items():
            setattr(project, field, value)
        await s.flush()
        await s.refresh(project)
        questions = await repo.latest_questions(s, [project.id])
    return _to_out(project, questions.get(project.id))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(project_id: uuid.UUID, user: CurrentUser, db: DB) -> Response:
    async with db.user_transaction(user) as s:
        project = await repo.get_project(s, user, project_id)
        if project is None:
            raise _NOT_FOUND
        await s.delete(project)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{project_id}/questions", response_model=list[ResearchQuestionOut])
async def list_questions(project_id: uuid.UUID, user: CurrentUser, db: DB) -> list[ResearchQuestionOut]:
    async with db.user_transaction(user) as s:
        if await repo.get_project(s, user, project_id) is None:
            raise _NOT_FOUND
        rows = await repo.list_questions(s, project_id)
    return [ResearchQuestionOut.model_validate(r) for r in rows]


@router.post(
    "/{project_id}/questions", response_model=ResearchQuestionOut, status_code=status.HTTP_201_CREATED
)
async def revise_question(
    project_id: uuid.UUID, body: ResearchQuestionCreate, user: CurrentUser, db: DB
) -> ResearchQuestionOut:
    async with db.user_transaction(user) as s:
        if await repo.get_project(s, user, project_id) is None:
            raise _NOT_FOUND
        question = await repo.add_question(s, project_id, body.text)
    return ResearchQuestionOut.model_validate(question)


@router.get("/{project_id}/audit", response_model=list[AuditEntryOut])
async def project_audit(
    project_id: uuid.UUID,
    user: CurrentUser,
    db: DB,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AuditEntryOut]:
    async with db.user_transaction(user) as s:
        rows = await repo.list_audit(s, user, project_id, limit=limit)
    return [AuditEntryOut.model_validate(r) for r in rows]
