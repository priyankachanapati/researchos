"""Phase 10 hardening on real Postgres and over HTTP: per-user rate limits (both tiers), per-user run
and model-spend limits, and the kill switch."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest

from app.core.auth import ClerkJWTVerifier
from app.db.session import Database
from app.main import create_app
from app.orchestration.service import StartOptions, WorkflowError, cancel_run, start_run
from app.rag.service import KnowledgeService

from ..conftest import new_user_id
from .conftest import FakeLLM, drain, make_user_project, valid_plan
from .test_workflow_api import _project, _settings

pytestmark = pytest.mark.db


@asynccontextmanager
async def _client(
    verifier: ClerkJWTVerifier, db: Database, **overrides: object
) -> AsyncIterator[httpx.AsyncClient]:
    settings = _settings("test-key").model_copy(update=overrides)
    app = create_app(settings, verifier=verifier, database=db, knowledge=KnowledgeService(generator=None))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


async def test_rate_limits_per_user_and_tier(
    verifier: ClerkJWTVerifier, database: Database, make_token
) -> None:  # type: ignore[no-untyped-def]
    async with _client(verifier, database, rate_limit_per_minute=6, expensive_rate_limit_per_minute=2) as api:
        h = {"Authorization": f"Bearer {make_token(new_user_id())}"}
        other = {"Authorization": f"Bearer {make_token(new_user_id())}"}
        pid = await _project(api, h)  # request 1
        codes = [
            (await api.post(f"/v1/projects/{pid}/rollback", json={"to": "design"}, headers=h)).status_code
            for _ in range(3)
        ]
        assert codes == [409, 409, 429]  # expensive tier: 2 per minute (409: nothing to roll back yet)
        limited = await api.post(f"/v1/projects/{pid}/rollback", json={"to": "design"}, headers=h)
        assert limited.status_code == 429 and int(limited.headers["Retry-After"]) >= 1
        assert (
            await api.get(f"/v1/projects/{pid}", headers=h)
        ).status_code == 200  # cheap request still allowed
        assert (
            await api.get(f"/v1/projects/{pid}", headers=h)
        ).status_code == 429  # general tier: 6 per minute
        assert (await api.get("/v1/me", headers=other)).status_code == 200  # another user is unaffected
        assert (await api.get("/v1/me")).status_code == 401  # unauthenticated requests are rejected first


async def test_run_limits_budget_and_kill_switch(database: Database, make_runner) -> None:  # type: ignore[no-untyped-def]
    user, p1 = await make_user_project(database)
    limits = StartOptions(agent_model="fake", llm_configured=True, max_active_runs_per_user=1)
    run = await start_run(database, user, p1, limits)
    async with database.user_transaction(user) as s:  # a second project of the same user
        from app.db import repositories as repo

        p2 = (
            await repo.create_project(
                s, title="Second", description=None, domain="ai_ml", research_question="Does it scale?"
            )
        )[0].id
    with pytest.raises(WorkflowError) as exc:
        await start_run(database, user, p2, limits)
    assert exc.value.status_code == 429 and "active run" in exc.value.message
    async with make_runner(FakeLLM([valid_plan()])) as runner:
        await drain(runner, run.id)  # planning: 1,350 fake tokens recorded for this user
    await cancel_run(database, user, run.id)

    with pytest.raises(WorkflowError) as exc:
        await start_run(
            database,
            user,
            p2,
            StartOptions(agent_model="fake", llm_configured=True, max_runs_per_user_per_day=1),
        )
    assert exc.value.status_code == 429 and "Daily run limit" in exc.value.message
    with pytest.raises(WorkflowError) as exc:
        await start_run(
            database,
            user,
            p2,
            StartOptions(agent_model="fake", llm_configured=True, max_tokens_per_user_per_day=1000),
        )
    assert exc.value.status_code == 429 and "1,350 of 1,000" in exc.value.message
    with pytest.raises(WorkflowError) as exc:
        await start_run(
            database, user, p2, StartOptions(agent_model="fake", llm_configured=True, agents_enabled=False)
        )
    assert exc.value.status_code == 503 and "paused" in exc.value.message
    assert (
        await start_run(database, user, p2, StartOptions(agent_model="fake", llm_configured=True))
    ).id  # no limits
