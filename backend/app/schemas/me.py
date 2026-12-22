from datetime import datetime

from pydantic import BaseModel

from app.core.auth import Role


class MeOut(BaseModel):
    id: str
    email: str | None
    display_name: str | None
    role: Role
    created_at: datetime
