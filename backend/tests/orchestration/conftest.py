"""Workflow test harness: real Postgres + real LangGraph checkpointer + scripted fake LLM."""

import copy
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest
from sqlalchemy import update

from app.agents.planning import ResearchPlanDraft
from app.core.auth import AuthenticatedUser
from app.db import repositories as repo
from app.db.models import Job
from app.db.session import Database
from app.llm.client import CallRecord, Meter
from app.orchestration import jobs
from app.orchestration.runner import WorkflowRunner, checkpoint_dsn
from app.orchestration.service import StartOptions
from app.symbolic.engine import default_engine

from ..conftest import new_user_id

OPTS = StartOptions(agent_model="fake-model", llm_configured=True)


def valid_plan(
    domain: str = "ai_ml", question: str = "Does hybrid retrieval improve RAG answer faithfulness?"
) -> dict[str, Any]:
    stages = (
        ["literature", "synthesis", "gaps", "experiment_design", "coding", "results", "report"]
        if domain == "ai_ml"
        else ["literature", "synthesis", "gaps", "report"]
    )
    resources = (
        [
            {"type": "dataset", "name": "BEIR", "purpose": "evaluation"},
            {"type": "library", "name": "rank_bm25", "purpose": "BM25"},
        ]
        if domain == "ai_ml"
        else [{"type": "literature_source", "name": "Semantic Scholar", "purpose": "search"}]
    )
    return {
        "title": "Hybrid retrieval for RAG faithfulness",
        "research_question": question,
        "summary": "Compare dense and hybrid retrieval for answer faithfulness.",
        "objectives": [
            {
                "id": "O1",
                "statement": "Review hybrid retrieval literature",
                "success_criteria": ["10+ relevant papers"],
            },
            {
                "id": "O2",
                "statement": "Measure faithfulness",
                "success_criteria": ["faithfulness delta with CI"],
            },
        ],
        "sub_questions": [
            {"id": "Q1", "question": "How is faithfulness measured?", "objective_ids": ["O1", "O2"]}
        ],
        "stages": [
            {
                "stage": st,
                "goal": f"{st} goal",
                "tasks": ["task"],
                "outputs": ["output"],
                "objective_ids": ["O1", "O2"],
            }
            for st in stages
        ],
        "search_queries": ["hybrid retrieval RAG", "BM25 dense fusion", "RAG faithfulness evaluation"],
        "scope": {"in_scope": ["English text"], "out_of_scope": ["multimodal"]},
        "resources": resources,
        "expected_outcomes": ["Evidence on whether hybrid retrieval helps"],
        "risks": [{"risk": "Small effect", "mitigation": "Use enough queries"}],
        "assumptions": ["CPU-scale experiments suffice"],
    }


def broken_plan() -> dict[str, Any]:
    p = valid_plan()
    p["stages"] = p["stages"][:3]  # PLAN-003: missing stages
    return p


class FakeLLM:
    """Returns scripted plans (or raises scripted errors) and meters like the real client."""

    model = "fake-model"

    def __init__(self, script: list[dict[str, Any] | Exception] | Callable[[int], dict[str, Any]]) -> None:
        self.script = script
        self.prompts: list[str] = []

    async def parse(
        self, *, schema: Any, system: str, user: str, agent: str, purpose: str, meter: Meter
    ) -> Any:
        self.prompts.append(user)
        n = len(self.prompts)
        item = self.script(n) if callable(self.script) else self.script[min(n, len(self.script)) - 1]
        if isinstance(item, Exception):
            await meter(CallRecord(agent, purpose, "fake", self.model, "h", 5, "error", error=str(item)))
            raise item
        await meter(
            CallRecord(agent, purpose, "fake", self.model, "h", 12, "ok", input_tokens=900, output_tokens=450)
        )
        return ResearchPlanDraft.model_validate(copy.deepcopy(item))


@pytest.fixture
def make_runner(database: Database, database_url: str) -> Callable[[Any], Any]:
    def factory(llm: Any) -> Any:
        return WorkflowRunner.open(database, checkpoint_dsn(database_url), llm=llm, rules=default_engine())

    return factory


async def drain(runner: WorkflowRunner, run_id: uuid.UUID, *, max_jobs: int = 10) -> int:
    """Process all ready jobs of one run (making delayed retries ready immediately)."""
    processed = 0
    for _ in range(max_jobs):
        async with runner.db.system_transaction() as s:
            await s.execute(
                update(Job).where(Job.run_id == run_id, Job.status == "queued").values(run_after=jobs_now())
            )
        job = await jobs.claim(runner.db, "test-worker", run_id=run_id)
        if job is None:
            return processed
        await runner.handle(job, "test-worker")
        processed += 1
    raise AssertionError("too many jobs")


def jobs_now() -> Any:
    from sqlalchemy import func

    return func.now()


async def make_user_project(
    db: Database,
    *,
    domain: str = "ai_ml",
    question: str | None = "Does hybrid retrieval improve RAG answer faithfulness?",
) -> tuple[AuthenticatedUser, uuid.UUID]:
    uid = new_user_id()
    user = AuthenticatedUser(user_id=uid, role="researcher", email=f"{uid}@example.test")
    async with db.user_transaction(user) as s:
        await repo.ensure_profile(s, user)
        project, _ = await repo.create_project(
            s, title="Hybrid RAG study", description="Context", domain=domain, research_question=question
        )
    return user, project.id


@pytest.fixture
async def user_project(database: Database) -> AsyncIterator[tuple[AuthenticatedUser, uuid.UUID]]:
    yield await make_user_project(database)
