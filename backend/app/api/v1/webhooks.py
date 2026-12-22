"""Clerk → ResearchOS user lifecycle sync.

- user.created / user.updated: upsert the profile's email, display name and avatar.
- user.deleted: delete the profile, which cascades to the user's projects and
  research questions (audit rows are retained, as the audit log is append-only).
"""

import json
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert

from app.api.deps import DB
from app.core.config import Settings
from app.core.webhooks import WebhookVerificationError, verify_svix_signature
from app.db.models import Profile

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
logger = logging.getLogger("researchos.webhooks")

MAX_BODY_BYTES = 256 * 1024


def _primary_email(data: dict[str, Any]) -> str | None:
    primary_id = data.get("primary_email_address_id")
    for item in data.get("email_addresses") or []:
        if isinstance(item, dict) and item.get("id") == primary_id:
            email = item.get("email_address")
            return email if isinstance(email, str) else None
    return None


def _display_name(data: dict[str, Any]) -> str | None:
    parts = [data.get("first_name"), data.get("last_name")]
    name = " ".join(p.strip() for p in parts if isinstance(p, str) and p.strip())
    if not name and isinstance(data.get("username"), str):
        name = data["username"].strip()
    return name[:120] or None


@router.post("/clerk", status_code=status.HTTP_204_NO_CONTENT)
async def clerk_webhook(request: Request, db: DB) -> None:
    settings: Settings = request.app.state.settings
    secret = settings.clerk_webhook_signing_secret
    if secret is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Webhook not configured")

    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Payload too large")
    try:
        verify_svix_signature(
            secret=secret.get_secret_value(),
            body=body,
            msg_id=request.headers.get("svix-id"),
            timestamp=request.headers.get("svix-timestamp"),
            signature_header=request.headers.get("svix-signature"),
        )
    except WebhookVerificationError as exc:
        logger.warning("rejected clerk webhook: %s", exc)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid signature") from None

    event = json.loads(body)
    event_type = event.get("type")
    data = event.get("data") or {}
    user_id = data.get("id")
    if not isinstance(user_id, str) or not user_id.startswith("user_"):
        return  # not a user event we handle; acknowledge so Clerk does not retry

    async with db.system_transaction(actor_type="system", actor_id="clerk-webhook") as s:
        if event_type in ("user.created", "user.updated"):
            values = {
                "email": _primary_email(data),
                "display_name": _display_name(data),
                "avatar_url": data.get("image_url") if isinstance(data.get("image_url"), str) else None,
            }
            stmt = insert(Profile).values(id=user_id, **values)
            await s.execute(stmt.on_conflict_do_update(index_elements=[Profile.id], set_=values))
        elif event_type == "user.deleted":
            await s.execute(delete(Profile).where(Profile.id == user_id))
    logger.info("processed clerk webhook %s for %s", event_type, user_id)
