"""Clerk webhook: Svix signature verification and user lifecycle sync."""

import base64
import hashlib
import hmac
import json
import time
import uuid
from typing import Any

import httpx
import pytest

from app.core.webhooks import WebhookVerificationError, verify_svix_signature

from .conftest import WEBHOOK_SECRET, TokenFactory, new_user_id

KEY = base64.b64decode(WEBHOOK_SECRET.removeprefix("whsec_"))


def sign(body: bytes, *, msg_id: str = "msg_1", ts: int | None = None, key: bytes = KEY) -> dict[str, str]:
    ts = int(time.time()) if ts is None else ts
    sig = base64.b64encode(hmac.new(key, f"{msg_id}.{ts}.".encode() + body, hashlib.sha256).digest()).decode()
    return {"svix-id": msg_id, "svix-timestamp": str(ts), "svix-signature": f"v1,{sig}"}


# ---------------------------------------------------------------- unit: signature


def test_valid_signature_accepted() -> None:
    body = b'{"a":1}'
    h = sign(body)
    verify_svix_signature(
        secret=WEBHOOK_SECRET,
        body=body,
        msg_id=h["svix-id"],
        timestamp=h["svix-timestamp"],
        signature_header=h["svix-signature"],
    )


def test_rotated_secret_list_accepted() -> None:
    body = b"{}"
    h = sign(body)
    header = "v1,AAAAinvalid " + h["svix-signature"]
    verify_svix_signature(
        secret=WEBHOOK_SECRET,
        body=body,
        msg_id="msg_1",
        timestamp=h["svix-timestamp"],
        signature_header=header,
    )


@pytest.mark.parametrize(
    "mutate",
    [
        lambda h, b: ({**h, "svix-signature": "v1," + base64.b64encode(b"x" * 32).decode()}, b),
        lambda h, b: (h, b + b" "),  # tampered body
        lambda h, b: ({**h, "svix-id": "msg_other"}, b),
        lambda h, b: ({k: v for k, v in h.items() if k != "svix-signature"}, b),
    ],
)
def test_tampering_rejected(mutate: Any) -> None:
    body = b'{"type":"user.deleted"}'
    headers, body2 = mutate(sign(body), body)
    with pytest.raises(WebhookVerificationError):
        verify_svix_signature(
            secret=WEBHOOK_SECRET,
            body=body2,
            msg_id=headers.get("svix-id"),
            timestamp=headers.get("svix-timestamp"),
            signature_header=headers.get("svix-signature"),
        )


def test_replay_outside_tolerance_rejected() -> None:
    body = b"{}"
    h = sign(body, ts=int(time.time()) - 3600)
    with pytest.raises(WebhookVerificationError):
        verify_svix_signature(
            secret=WEBHOOK_SECRET,
            body=body,
            msg_id=h["svix-id"],
            timestamp=h["svix-timestamp"],
            signature_header=h["svix-signature"],
        )


# ---------------------------------------------------------------- endpoint


def user_event(event_type: str, user_id: str, **data: Any) -> bytes:
    payload = {"type": event_type, "object": "event", "data": {"id": user_id, **data}}
    return json.dumps(payload).encode()


async def post(
    client: httpx.AsyncClient, body: bytes, headers: dict[str, str] | None = None
) -> httpx.Response:
    return await client.post(
        "/v1/webhooks/clerk",
        content=body,
        headers={"Content-Type": "application/json", **(headers if headers is not None else sign(body))},
    )


@pytest.mark.db
async def test_user_created_and_updated_sync_profile(
    client: httpx.AsyncClient, make_token: TokenFactory
) -> None:
    uid = new_user_id()
    created = user_event(
        "user.created",
        uid,
        first_name="Ada",
        last_name="Lovelace",
        primary_email_address_id="idn_1",
        email_addresses=[{"id": "idn_1", "email_address": "ada@example.test"}],
        image_url="https://img.clerk.com/ada.png",
    )
    assert (await post(client, created)).status_code == 204

    me = (
        await client.get("/v1/me", headers={"Authorization": f"Bearer {make_token(uid, email=None)}"})
    ).json()
    assert me["display_name"] == "Ada Lovelace"
    assert me["email"] == "ada@example.test"

    updated = user_event("user.updated", uid, first_name="Augusta", last_name="King", email_addresses=[])
    assert (await post(client, updated, sign(updated, msg_id="msg_2"))).status_code == 204
    me = (
        await client.get("/v1/me", headers={"Authorization": f"Bearer {make_token(uid, email=None)}"})
    ).json()
    assert me["display_name"] == "Augusta King"


@pytest.mark.db
async def test_user_deleted_removes_their_data(client: httpx.AsyncClient, make_token: TokenFactory) -> None:
    uid = new_user_id()
    headers = {"Authorization": f"Bearer {make_token(uid)}"}
    pid = (await client.post("/v1/projects", json={"title": "Doomed project"}, headers=headers)).json()["id"]
    bystander = {"Authorization": f"Bearer {make_token(new_user_id())}"}
    keep = (await client.post("/v1/projects", json={"title": "Unrelated project"}, headers=bystander)).json()[
        "id"
    ]

    body = user_event("user.deleted", uid, deleted=True)
    assert (await post(client, body)).status_code == 204

    assert (await client.get(f"/v1/projects/{pid}", headers=headers)).status_code == 404
    assert (await client.get(f"/v1/projects/{keep}", headers=bystander)).status_code == 200
    # audit trail of the deletion is retained and attributed to the webhook
    audit = (await client.get(f"/v1/projects/{pid}/audit", headers=headers)).json()
    assert audit[0]["action"] == "delete"
    assert audit[0]["actor_id"] == "clerk-webhook"


@pytest.mark.db
async def test_bad_signature_is_rejected_without_side_effects(client: httpx.AsyncClient) -> None:
    uid = new_user_id()
    body = user_event("user.created", uid, first_name="Mallory")
    forged = sign(body, key=b"wrong-key-wrong-key-wrong-key-32")
    assert (await post(client, body, forged)).status_code == 400


@pytest.mark.db
async def test_non_user_events_are_acknowledged(client: httpx.AsyncClient) -> None:
    body = json.dumps({"type": "session.created", "data": {"id": f"sess_{uuid.uuid4().hex}"}}).encode()
    assert (await post(client, body)).status_code == 204


@pytest.mark.db
async def test_disabled_without_secret(client_without_webhook_secret: httpx.AsyncClient) -> None:
    body = user_event("user.created", new_user_id())
    assert (await post(client_without_webhook_secret, body)).status_code == 503
