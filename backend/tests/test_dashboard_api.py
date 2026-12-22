"""Dashboard summary, activity feed and project list filtering."""

import httpx
import pytest

from .conftest import TokenFactory, new_user_id

pytestmark = pytest.mark.db


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def create(client: httpx.AsyncClient, h: dict[str, str], title: str, **extra: object) -> str:
    r = await client.post("/v1/projects", json={"title": title, **extra}, headers=h)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def test_summary_counts_only_own_projects(client: httpx.AsyncClient, make_token: TokenFactory) -> None:
    me = auth(make_token(new_user_id()))
    other = auth(make_token(new_user_id()))

    empty = (await client.get("/v1/dashboard/summary", headers=me)).json()
    assert empty["total_projects"] == 0
    assert empty["active_runs"] == 0 and empty["pending_approvals"] == 0
    assert empty["last_activity_at"] is None
    assert set(empty["by_status"]) == {"draft", "active", "paused", "completed", "archived"}

    a = await create(client, me, "Project alpha", research_question="What is the first question here?")
    await create(client, me, "Project beta")
    await client.patch(f"/v1/projects/{a}", json={"status": "archived"}, headers=me)
    await client.post(f"/v1/projects/{a}/questions", json={"text": "A revised research question"}, headers=me)
    await create(client, other, "Someone else's project")

    s = (await client.get("/v1/dashboard/summary", headers=me)).json()
    assert s["total_projects"] == 2
    assert s["by_status"]["draft"] == 1
    assert s["by_status"]["archived"] == 1
    assert s["research_question_versions"] == 2
    assert s["last_activity_at"] is not None


async def test_activity_feed_spans_projects_and_is_isolated(
    client: httpx.AsyncClient, make_token: TokenFactory
) -> None:
    me = auth(make_token(new_user_id()))
    other = auth(make_token(new_user_id()))
    a = await create(client, me, "First project")
    b = await create(client, me, "Second project")
    await create(client, other, "Hidden project")
    await client.delete(f"/v1/projects/{a}", headers=me)

    feed = (await client.get("/v1/activity", headers=me)).json()
    assert [(e["action"], e["project_id"]) for e in feed] == [("delete", a), ("insert", b), ("insert", a)]
    assert feed[0]["project_title"] is None  # deleted project
    assert feed[1]["project_title"] == "Second project"
    assert all(e["project_title"] != "Hidden project" for e in feed)


async def test_list_filters_search_and_total(client: httpx.AsyncClient, make_token: TokenFactory) -> None:
    me = auth(make_token(new_user_id()))
    rag = await create(client, me, "Hybrid RAG evaluation", description="BM25 plus dense retrieval")
    await create(client, me, "Transformer pruning")
    old = await create(client, me, "Old archived study")
    await client.patch(f"/v1/projects/{old}", json={"status": "archived"}, headers=me)

    all_ = (await client.get("/v1/projects", headers=me)).json()
    assert all_["total"] == 3

    page = (await client.get("/v1/projects", params={"limit": 2}, headers=me)).json()
    assert len(page["items"]) == 2 and page["total"] == 3

    drafts = (await client.get("/v1/projects", params={"status": "draft"}, headers=me)).json()
    assert drafts["total"] == 2

    multi = (
        await client.get("/v1/projects", params=[("status", "draft"), ("status", "archived")], headers=me)
    ).json()
    assert multi["total"] == 3

    found = (await client.get("/v1/projects", params={"q": "dense"}, headers=me)).json()
    assert [p["id"] for p in found["items"]] == [rag]

    # LIKE wildcards in the search term are treated literally
    assert (await client.get("/v1/projects", params={"q": "%"}, headers=me)).json()["total"] == 0
    assert (await client.get("/v1/projects", params={"status": "bogus"}, headers=me)).status_code == 422
