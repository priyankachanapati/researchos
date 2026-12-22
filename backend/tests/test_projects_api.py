"""Projects API: CRUD behaviour and cross-user isolation at the HTTP layer."""

import uuid

import httpx
import pytest

from .conftest import TokenFactory, new_user_id

pytestmark = pytest.mark.db


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def alice(make_token: TokenFactory) -> dict[str, str]:
    return auth(make_token(new_user_id()))


@pytest.fixture
def bob(make_token: TokenFactory) -> dict[str, str]:
    return auth(make_token(new_user_id()))


async def _create(client: httpx.AsyncClient, headers: dict[str, str], **body: object) -> dict[str, object]:
    payload = {"title": "Efficient retrieval for RAG", **body}
    r = await client.post("/v1/projects", json=payload, headers=headers)
    assert r.status_code == 201, r.text
    data: dict[str, object] = r.json()
    return data


async def test_me_creates_profile(client: httpx.AsyncClient, make_token: TokenFactory) -> None:
    uid = new_user_id()
    r = await client.get("/v1/me", headers=auth(make_token(uid)))
    assert r.status_code == 200
    assert r.json()["id"] == uid
    assert r.json()["role"] == "researcher"
    # idempotent
    assert (await client.get("/v1/me", headers=auth(make_token(uid)))).status_code == 200


async def test_create_and_read_project(client: httpx.AsyncClient, alice: dict[str, str]) -> None:
    created = await _create(
        client, alice, description="Hybrid search study", research_question="Does BM25 + dense fusion help?"
    )
    assert created["status"] == "draft"
    assert created["domain"] == "ai_ml"
    assert created["current_stage"] is None
    assert created["research_question"]["version"] == 1  # type: ignore[index]

    r = await client.get(f"/v1/projects/{created['id']}", headers=alice)
    assert r.status_code == 200
    assert r.json()["title"] == "Efficient retrieval for RAG"

    listing = (await client.get("/v1/projects", headers=alice)).json()
    assert [p["id"] for p in listing["items"]] == [created["id"]]


async def test_validation(client: httpx.AsyncClient, alice: dict[str, str]) -> None:
    for body in (
        {"title": "ab"},
        {"title": "x" * 201},
        {"title": "Valid title", "research_question": "short"},
        {"title": "Valid title", "domain": "biology"},
        {"title": "Valid title", "owner_id": "user_someoneelse"},  # extra fields forbidden
    ):
        r = await client.post("/v1/projects", json=body, headers=alice)
        assert r.status_code == 422, body


async def test_update_and_status_rules(client: httpx.AsyncClient, alice: dict[str, str]) -> None:
    pid = (await _create(client, alice))["id"]
    r = await client.patch(
        f"/v1/projects/{pid}", json={"title": "Renamed project", "status": "archived"}, headers=alice
    )
    assert r.status_code == 200
    assert r.json()["title"] == "Renamed project"
    assert r.json()["status"] == "archived"
    # workflow-owned statuses and fields cannot be set by hand
    assert (
        await client.patch(f"/v1/projects/{pid}", json={"status": "completed"}, headers=alice)
    ).status_code == 422
    assert (
        await client.patch(f"/v1/projects/{pid}", json={"current_stage": "report"}, headers=alice)
    ).status_code == 422


async def test_question_versions(client: httpx.AsyncClient, alice: dict[str, str]) -> None:
    pid = (await _create(client, alice, research_question="Initial research question text"))["id"]
    r = await client.post(
        f"/v1/projects/{pid}/questions", json={"text": "Refined research question text"}, headers=alice
    )
    assert r.status_code == 201
    assert r.json()["version"] == 2
    versions = (await client.get(f"/v1/projects/{pid}/questions", headers=alice)).json()
    assert [v["version"] for v in versions] == [2, 1]
    project = (await client.get(f"/v1/projects/{pid}", headers=alice)).json()
    assert project["research_question"]["text"] == "Refined research question text"


async def test_audit_trail_records_changes(client: httpx.AsyncClient, alice: dict[str, str]) -> None:
    pid = (await _create(client, alice))["id"]
    await client.patch(f"/v1/projects/{pid}", json={"title": "Audited title"}, headers=alice)
    entries = (await client.get(f"/v1/projects/{pid}/audit", headers=alice)).json()
    actions = [(e["action"], e["entity_type"]) for e in entries]
    assert actions == [("update", "projects"), ("insert", "projects")]
    assert entries[0]["actor_type"] == "user"
    assert entries[0]["diff"]["title"]["new"] == "Audited title"


async def test_delete(client: httpx.AsyncClient, alice: dict[str, str]) -> None:
    pid = (await _create(client, alice))["id"]
    assert (await client.delete(f"/v1/projects/{pid}", headers=alice)).status_code == 204
    assert (await client.get(f"/v1/projects/{pid}", headers=alice)).status_code == 404


async def test_user_cannot_access_another_users_project(
    client: httpx.AsyncClient, alice: dict[str, str], bob: dict[str, str]
) -> None:
    pid = (await _create(client, alice, research_question="Alice's private research question"))["id"]

    assert (await client.get(f"/v1/projects/{pid}", headers=bob)).status_code == 404
    assert (
        await client.patch(f"/v1/projects/{pid}", json={"title": "Hijacked"}, headers=bob)
    ).status_code == 404
    assert (await client.delete(f"/v1/projects/{pid}", headers=bob)).status_code == 404
    assert (await client.get(f"/v1/projects/{pid}/questions", headers=bob)).status_code == 404
    assert (
        await client.post(
            f"/v1/projects/{pid}/questions", json={"text": "Injected question text"}, headers=bob
        )
    ).status_code == 404
    assert (await client.get(f"/v1/projects/{pid}/audit", headers=bob)).json() == []
    assert (await client.get("/v1/projects", headers=bob)).json()["items"] == []

    # Alice's data is untouched
    project = (await client.get(f"/v1/projects/{pid}", headers=alice)).json()
    assert project["title"] == "Efficient retrieval for RAG"
    assert project["research_question"]["version"] == 1


async def test_unknown_project_is_404(client: httpx.AsyncClient, alice: dict[str, str]) -> None:
    assert (await client.get(f"/v1/projects/{uuid.uuid4()}", headers=alice)).status_code == 404
