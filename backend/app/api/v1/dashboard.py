from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import DB, CurrentUser
from app.db import repositories as repo
from app.schemas.projects import ActivityEntryOut, DashboardSummary

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard/summary", response_model=DashboardSummary)
async def summary(user: CurrentUser, db: DB) -> DashboardSummary:
    """Counts computed from the caller's own rows (no estimates, no cached figures)."""
    async with db.user_transaction(user) as s:
        data = await repo.project_summary(s, user)
    return DashboardSummary.model_validate(data)


@router.get("/activity", response_model=list[ActivityEntryOut])
async def activity(
    user: CurrentUser, db: DB, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[ActivityEntryOut]:
    """Recent audit entries across all of the caller's projects, newest first."""
    async with db.user_transaction(user) as s:
        rows = await repo.list_activity(s, user, limit=limit)
    return [
        ActivityEntryOut.model_validate(entry).model_copy(update={"project_title": title})
        for entry, title in rows
    ]
