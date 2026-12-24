"""Workflow HTTP API: runs, event polling, plans with rule traces, approvals inbox, decisions."""

import uuid
from collections.abc import AsyncIterator

import httpx
import pytest

from app.core.auth import ClerkJWTVerifier
from app.db.session import Database
from app.main import create_app
from app.rag.service import KnowledgeService

from ..conftest import ISSUER, ORIGIN, TokenFactory, new_user_id
from .conftest import FakeLLM, broken_plan, drain, valid_plan

pytestmark = pytest.mark.db


def _settings(api_key: str | None):  # type: ignore[no-untyped-def]
    from app.core.config import Settings

    return Settings(
        _env_file=None,  # hermetic: never read the developer's backend/.env (real keys)
        environment="test",
        database_url="postgresql+psycopg://unused@localhost/none",  # type: ignore[arg-type]
        clerk_issuer=ISSUER,
        clerk_authorized_parties=[ORIGIN],
        cors_origins=[ORIGIN],
        groq_api_key=api_key,  # type: ignore[arg-type]
    )


async def _client(
    verifier: ClerkJWTVerifier, db: Database, api_key: str | None
) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(
        _settings(api_key), verifier=verifier, database=db, knowledge=KnowledgeService(generator=None)
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


@pytest.fixture
async def api(verifier: ClerkJWTVerifier, database: Database) -> AsyncIterator[httpx.AsyncClient]:
    async for c in _client(verifier, database, "test-key"):
        yield c


async def _project(c: httpx.AsyncClient, h: dict[str, str], **extra: object) -> str:
    body = {
        "title": "Hybrid RAG",
        "research_question": "Does hybrid retrieval improve RAG answer faithfulness?",
        **extra,
    }
    r = await c.post("/v1/projects", json=body, headers=h)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def test_full_flow_over_http(
    api: httpx.AsyncClient, database: Database, make_runner, make_token: TokenFactory
) -> None:  # type: ignore[no-untyped-def]
    h = {"Authorization": f"Bearer {make_token(new_user_id())}"}
    caps = (await api.get("/v1/system/capabilities", headers=h)).json()
    assert caps == {
        "agents_enabled": True,
        "agent_model": "groq/openai/gpt-oss-120b",
        "kb_answers_enabled": False,
        "sandbox_enabled": False,
    }
    pid = await _project(api, h)

    r = await api.post(f"/v1/projects/{pid}/runs", headers=h)
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["status"] == "queued" and isinstance(run["seed"], int)
    assert (await api.post(f"/v1/projects/{pid}/runs", headers=h)).status_code == 409

    events = (await api.get(f"/v1/runs/{run['id']}/events", headers=h)).json()
    assert [e["type"] for e in events] == ["run.queued"]
    cursor = events[-1]["id"]

    async with make_runner(FakeLLM([valid_plan()])) as runner:
        await drain(runner, uuid.UUID(run["id"]))
        new = (await api.get(f"/v1/runs/{run['id']}/events", params={"after_id": cursor}, headers=h)).json()
        assert [e["type"] for e in new] == [
            "run.started",
            "stage.started",
            "llm.call",
            "plan.created",
            "approval.requested",
        ]
        assert all(e["id"] > cursor for e in new)

        detail = (await api.get(f"/v1/runs/{run['id']}", headers=h)).json()
        assert detail["run"]["status"] == "waiting_approval" and detail["pending_approval_id"]
        assert detail["usage"]["calls"] == 1 and detail["usage"]["input_tokens"] == 900
        assert [s["status"] for s in detail["stages"]] == ["waiting_approval"]

        inbox = (await api.get("/v1/approvals", headers=h)).json()
        assert len(inbox) == 1 and inbox[0]["project_title"] == "Hybrid RAG" and inbox[0]["gate"] == "plan"
        plans = (await api.get(f"/v1/projects/{pid}/plans", headers=h)).json()
        plan = (await api.get(f"/v1/plans/{plans[0]['id']}", headers=h)).json()
        assert plan["plan"]["content"]["title"] == "Hybrid retrieval for RAG faithfulness"
        assert len(plan["evaluations"]) == 8 and plan["evaluations"][0]["title"]
        assert plan["approval"]["status"] == "pending"

        bad = await api.post(
            f"/v1/approvals/{inbox[0]['id']}/decision", json={"decision": "maybe"}, headers=h
        )
        assert bad.status_code == 422
        ok = await api.post(
            f"/v1/approvals/{inbox[0]['id']}/decision", json={"decision": "approve"}, headers=h
        )
        assert ok.status_code == 200 and ok.json()["status"] == "approved"
        await drain(runner, uuid.UUID(run["id"]))

        # gap selection gate
        gate = (await api.get("/v1/approvals", headers=h)).json()
        assert [a["gate"] for a in gate] == ["gap"]
        sets = (await api.get(f"/v1/projects/{pid}/gap-sets", headers=h)).json()
        gset = (await api.get(f"/v1/gap-sets/{sets[0]['id']}", headers=h)).json()
        assert gset["approval"]["status"] == "pending" and len(gset["gaps"]) == 3
        url = f"/v1/approvals/{gate[0]['id']}/decision"
        missing = await api.post(url, json={"decision": "approve"}, headers=h)
        assert missing.status_code == 422 and missing.json()["detail"]["details"]["rule"] == "GAPSEL-001"
        foreign = await api.post(
            url, json={"decision": "approve", "selected_gap_id": str(uuid.uuid4())}, headers=h
        )
        assert foreign.status_code == 422
        chosen = gset["gaps"][1]["id"]
        sel = await api.post(url, json={"decision": "approve", "selected_gap_id": chosen}, headers=h)
        assert sel.status_code == 200
        await drain(runner, uuid.UUID(run["id"]))

        # experiment design gate
        exps = (await api.get(f"/v1/projects/{pid}/experiments", headers=h)).json()
        exp = (await api.get(f"/v1/experiments/{exps[0]['id']}", headers=h)).json()
        assert exp["approval"]["status"] == "pending" and exp["experiment"]["rules_passed"]
        assert exp["gap_title"] == gset["gaps"][1]["title"] and len(exp["evaluations"]) == 7
        pending = (await api.get("/v1/approvals", headers=h)).json()
        assert [a["gate"] for a in pending] == ["design"]
        bad = await api.post(
            f"/v1/approvals/{pending[0]['id']}/decision",
            json={"decision": "approve", "selected_gap_id": chosen},
            headers=h,
        )
        assert bad.status_code == 422
        ok = await api.post(
            f"/v1/approvals/{pending[0]['id']}/decision", json={"decision": "approve"}, headers=h
        )
        assert ok.status_code == 200
        await drain(runner, uuid.UUID(run["id"]))

        # code gate: the fake model's first draft imported requests; the repair passed
        exp = (await api.get(f"/v1/experiments/{exps[0]['id']}", headers=h)).json()
        code = (await api.get(f"/v1/experiment-code/{exp['code'][0]['id']}", headers=h)).json()
        assert code["code"]["ready"] and len(code["code"]["attempts"]) == 2
        assert "CODE-002" in code["code"]["attempts"][0]["problems"][0]  # networking import blocked
        assert [e["kind"] for e in code["executions"]] == ["smoke"] and code["executions"][0][
            "status"
        ] == "succeeded"
        pending = (await api.get("/v1/approvals", headers=h)).json()
        assert [a["gate"] for a in pending] == ["code"]
        ok = await api.post(
            f"/v1/approvals/{pending[0]['id']}/decision", json={"decision": "approve"}, headers=h
        )
        assert ok.status_code == 200
        await drain(runner, uuid.UUID(run["id"]))
        final_exp = (await api.get(f"/v1/experiments/{exps[0]['id']}", headers=h)).json()
        assert final_exp["latest_execution"]["status"] == "succeeded"
        assert final_exp["latest_execution"]["results"]["conditions"][1]["metrics"]["accuracy"] == 0.86
        analyses = (await api.get(f"/v1/projects/{pid}/analyses", headers=h)).json()
        assert len(analyses) == 1 and analyses[0]["version"] == 1
        result = (await api.get(f"/v1/analyses/{analyses[0]['id']}", headers=h)).json()
        assert result["execution"]["kind"] == "full" and result["experiment_version"] == 1
        assert result["analysis"]["statistics"]["comparisons"][0]["id"] == "rrf_vs_dense_only:accuracy"
        assert {e["rule_id"] for e in result["evaluations"]} >= {"RES-001", "RES-002", "RES-003", "RES-007"}
        other = {"Authorization": f"Bearer {make_token(new_user_id())}"}
        assert (await api.get(f"/v1/analyses/{analyses[0]['id']}", headers=other)).status_code == 404
        assert (await api.get(f"/v1/projects/{pid}/analyses", headers=other)).status_code == 404

        # Report: draft awaiting the final review, numbered citations, references from metadata
        reports = (await api.get(f"/v1/projects/{pid}/reports", headers=h)).json()
        assert [r["status"] for r in reports] == ["pending_approval"] and reports[0]["rules_passed"]
        rep = (await api.get(f"/v1/reports/{reports[0]['id']}", headers=h)).json()
        refs = rep["report"]["references_list"]
        assert refs and [r["number"] for r in refs] == list(range(1, len(refs) + 1))
        assert "[1" in rep["numbered"]["related_work"] and "[P" not in rep["numbered"]["related_work"]
        assert {e["rule_id"] for e in rep["evaluations"]} == {f"REP-00{i}" for i in range(1, 10)}
        assert rep["provenance"]["code_version"] == 1 and rep["statistics"]["comparisons"]
        pdf = await api.get(f"/v1/reports/{reports[0]['id']}/export", params={"format": "pdf"}, headers=h)
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
        assert pdf.headers["content-type"] == "application/pdf"
        docx = await api.get(f"/v1/reports/{reports[0]['id']}/export", params={"format": "docx"}, headers=h)
        assert docx.status_code == 200 and docx.content.startswith(b"PK")
        for path in (
            f"/v1/reports/{reports[0]['id']}",
            f"/v1/reports/{reports[0]['id']}/export",
            f"/v1/projects/{pid}/reports",
        ):
            assert (await api.get(path, headers=other)).status_code == 404, path
        pending = (await api.get("/v1/approvals", headers=h)).json()
        assert [a["gate"] for a in pending] == ["report"]
        ok = await api.post(
            f"/v1/approvals/{pending[0]['id']}/decision", json={"decision": "approve"}, headers=h
        )
        assert ok.status_code == 200
        await drain(runner, uuid.UUID(run["id"]))
        final_rep = (await api.get(f"/v1/reports/{reports[0]['id']}", headers=h)).json()
        assert final_rep["report"]["status"] == "approved"

    detail = (await api.get(f"/v1/runs/{run['id']}", headers=h)).json()
    assert detail["run"]["status"] == "completed" and detail["stages"][0]["status"] == "succeeded"
    assert detail["run"]["completed_through"] == "report"
    assert (await api.get("/v1/approvals", headers=h)).json() == []
    decided = (await api.get("/v1/approvals", params={"status": "decided"}, headers=h)).json()
    assert sorted(a["gate"] for a in decided) == ["code", "design", "gap", "plan", "report"]
    final = (await api.get(f"/v1/gap-sets/{sets[0]['id']}", headers=h)).json()
    assert final["gap_set"]["status"] == "selected" and final["gap_set"]["selected_gap_id"] == chosen
    project = (await api.get(f"/v1/projects/{pid}", headers=h)).json()
    assert project["status"] == "completed" and project["current_stage"] == "report"


async def test_approval_rule_blocks_over_http(
    api: httpx.AsyncClient, make_runner, make_token: TokenFactory
) -> None:  # type: ignore[no-untyped-def]
    h = {"Authorization": f"Bearer {make_token(new_user_id())}"}
    pid = await _project(api, h)
    run = (await api.post(f"/v1/projects/{pid}/runs", headers=h)).json()
    async with make_runner(FakeLLM([broken_plan()])) as runner:
        await drain(runner, uuid.UUID(run["id"]))
    approval = (await api.get("/v1/approvals", headers=h)).json()[0]
    r = await api.post(f"/v1/approvals/{approval['id']}/decision", json={"decision": "approve"}, headers=h)
    assert r.status_code == 422 and r.json()["detail"]["details"]["rule"] == "APPROVAL-001"
    r = await api.post(
        f"/v1/approvals/{approval['id']}/decision", json={"decision": "request_revision"}, headers=h
    )
    assert r.status_code == 422  # feedback required


async def test_cancel_and_isolation(api: httpx.AsyncClient, make_token: TokenFactory) -> None:
    owner = {"Authorization": f"Bearer {make_token(new_user_id())}"}
    other = {"Authorization": f"Bearer {make_token(new_user_id())}"}
    pid = await _project(api, owner)
    run = (await api.post(f"/v1/projects/{pid}/runs", headers=owner)).json()
    for path in (
        f"/v1/runs/{run['id']}",
        f"/v1/runs/{run['id']}/events",
        f"/v1/projects/{pid}/runs",
        f"/v1/projects/{pid}/plans",
    ):
        assert (await api.get(path, headers=other)).status_code == 404, path
    assert (await api.post(f"/v1/projects/{pid}/runs", headers=other)).status_code == 404
    assert (await api.post(f"/v1/runs/{run['id']}/cancel", headers=other)).status_code == 404
    r = await api.post(f"/v1/runs/{run['id']}/cancel", headers=owner)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert (await api.post(f"/v1/runs/{run['id']}/cancel", headers=owner)).status_code == 409


async def test_agents_disabled_without_key(
    verifier: ClerkJWTVerifier, database: Database, make_token: TokenFactory
) -> None:
    h = {"Authorization": f"Bearer {make_token(new_user_id())}"}
    async for c in _client(verifier, database, None):
        assert (await c.get("/v1/system/capabilities", headers=h)).json()["agents_enabled"] is False
        pid = await _project(c, h)
        r = await c.post(f"/v1/projects/{pid}/runs", headers=h)
        assert r.status_code == 503 and "not configured" in r.json()["detail"]
        rules = (await c.get("/v1/rules", headers=h)).json()
        assert {"PLAN-001", "APPROVAL-001"} <= {x["id"] for x in rules} and all(x["rationale"] for x in rules)
