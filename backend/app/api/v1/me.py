from fastapi import APIRouter

from app.api.deps import DB, CurrentUser
from app.db import repositories as repo
from app.schemas.me import MeOut

router = APIRouter(tags=["identity"])


@router.get("/me", response_model=MeOut)
async def me(user: CurrentUser, db: DB) -> MeOut:
    """Returns the caller's profile, creating it on first sign-in."""
    async with db.user_transaction(user) as s:
        profile = await repo.ensure_profile(s, user)
    return MeOut(
        id=profile.id,
        email=profile.email,
        display_name=profile.display_name,
        role=user.role,
        created_at=profile.created_at,
    )
