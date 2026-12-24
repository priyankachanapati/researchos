"""Executes workflow jobs against the checkpointed LangGraph graph."""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command

from app.core.config import Settings, build_llm
from app.db.models import Job, ProjectStatus, RunStatus
from app.db.session import Database
from app.energy.tracker import EnergyConfig, JobEnergy
from app.llm.client import LLMCallError, LLMNotConfiguredError, StructuredLLM
from app.orchestration import jobs, store
from app.orchestration.errors import public_error
from app.orchestration.experiment_stage import ExperimentToolkit
from app.orchestration.graph import ENGINE, Deps, build_graph
from app.orchestration.literature_stage import LiteratureToolkit
from app.orchestration.store import RunRef
from app.symbolic.engine import RuleEngine, default_engine

logger = logging.getLogger("researchos.worker")

TERMINAL = (RunStatus.completed, RunStatus.failed, RunStatus.cancelled)
# Errors that retrying cannot fix: fail the run immediately and say why.
PERMANENT = (LLMNotConfiguredError, LookupError, ValueError)


def checkpoint_dsn(database_url: str) -> str:
    """psycopg DSN for the LangGraph checkpointer, confined to the private `langgraph` schema."""
    parts = urlsplit(database_url.replace("postgresql+psycopg://", "postgresql://", 1))
    opt = "options=" + quote("-c search_path=langgraph")
    query = f"{parts.query}&{opt}" if parts.query else opt
    return urlunsplit(parts._replace(query=query))


def llm_from_settings(settings: Settings) -> StructuredLLM | None:
    return build_llm(settings)


class WorkflowRunner:
    def __init__(self, db: Database, graph: Any, energy: EnergyConfig | None = None) -> None:
        self.db = db
        self.graph = graph
        self.energy = energy

    @classmethod
    @asynccontextmanager
    async def open(
        cls,
        db: Database,
        checkpoint_url: str,
        *,
        llm: StructuredLLM | None,
        rules: RuleEngine | None = None,
        literature: LiteratureToolkit | None = None,
        experiments: ExperimentToolkit | None = None,
        energy: EnergyConfig | None = None,
        token_budget: int | None = None,
        max_plan_changes: int = 2,
    ) -> AsyncIterator["WorkflowRunner"]:
        async with AsyncPostgresSaver.from_conn_string(checkpoint_url) as saver:
            await saver.setup()
            deps = Deps(
                db=db,
                llm=llm,
                rules=rules or default_engine(),
                literature=literature,
                experiments=experiments,
                token_budget=token_budget,
                max_plan_changes=max_plan_changes,
            )
            graph = build_graph(deps).compile(checkpointer=saver)
            yield cls(db, graph, energy)

    async def process(self, job: Job) -> None:
        run_id = job.run_id
        assert run_id is not None
        async with self.db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            run = await store.load_run(s, run_id)
            if run is None or run.status in TERMINAL:
                return  # cancelled or already finished: nothing to do
            ref = RunRef(run.id, run.project_id, run.owner_id)
            if run.started_at is None:
                await store.set_run(s, run.id, started_at=store.now())
                await store.emit(s, ref, agent=ENGINE, type="run.started", message="Workflow started")

        config: Any = {"configurable": {"thread_id": str(run_id)}}
        snapshot = await self.graph.aget_state(config)
        pending_interrupt = any(t.interrupts for t in snapshot.tasks)
        if job.kind == "run.start":
            # A checkpoint means a previous attempt crashed mid-run: continue, don't restart.
            inp: Any = (
                None
                if snapshot.next
                else {
                    "run_id": str(run_id),
                    "project_id": str(ref.project_id),
                    "owner_id": ref.owner_id,
                    "plan_id": None,
                    "revision_feedback": None,
                    "decision": None,
                    "start_from": job.payload.get("start_from", "planning"),
                    "approved_plan_id": job.payload.get("approved_plan_id"),
                    "synthesis_id": job.payload.get("synthesis_id"),
                    "selected_gap_id": job.payload.get("selected_gap_id"),
                    "experiment_id": job.payload.get("experiment_id"),
                    "execution_id": job.payload.get("execution_id"),
                    "analysis_id": job.payload.get("analysis_id"),
                }
            )
        elif job.kind == "run.resume":
            inp = Command(resume=job.payload["decision"]) if pending_interrupt else None
        else:
            raise ValueError(f"unknown job kind {job.kind}")
        await self.graph.ainvoke(inp, config)

    async def fail_run(self, run_id: uuid.UUID, message: str, attempts: int = 1) -> None:
        async with self.db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            run = await store.load_run(s, run_id)
            if run is None or run.status in TERMINAL:
                return
            ref = RunRef(run.id, run.project_id, run.owner_id)
            failed_stage, resume = run.current_stage, run.completed_through
            await store.set_run(
                s, run.id, status=RunStatus.failed, error=message[:2000], finished_at=store.now()
            )
            await store.cancel_pending_approvals(s, run.id)
            await store.set_project_workflow(s, run.project_id, ProjectStatus.paused, run.completed_through)
            await store.emit(
                s,
                ref,
                agent=ENGINE,
                type="run.failed",
                stage=run.current_stage,
                message=f"Run failed: {message}",
            )
        from app.controller.review import record_failure

        await record_failure(
            self.db,
            ref,
            failed_stage,
            message,
            resume.value if resume is not None else None,
            attempts,
        )

    async def handle(self, job: Job, worker_id: str) -> None:
        """Process one claimed job with heartbeats, retries and failure accounting."""
        beat = asyncio.create_task(self._heartbeat(job.id, worker_id))
        try:
            if self.energy is not None:
                async with JobEnergy(self.db, self.energy, job.run_id, job.id):
                    await self.process(job)
            else:
                await self.process(job)
        except PERMANENT as exc:
            await jobs.retry_or_fail(self.db, job, str(exc), retryable=False)
            if job.run_id:
                await self.fail_run(job.run_id, public_error(exc), job.attempts)
        except LLMCallError as exc:
            await self._retry(job, exc, retryable=exc.retryable)
        except Exception as exc:
            logger.exception("job %s failed", job.id)
            await self._retry(job, exc, retryable=True)
        else:
            await jobs.complete(self.db, job.id)
        finally:
            beat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await beat

    async def _retry(self, job: Job, exc: Exception, *, retryable: bool) -> None:
        message = f"{type(exc).__name__}: {public_error(exc)}"
        requeued = await jobs.retry_or_fail(self.db, job, message, retryable=retryable)
        if not job.run_id:
            return
        if requeued:
            async with self.db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
                run = await store.load_run(s, job.run_id)
                if run is not None:
                    await store.emit(
                        s,
                        RunRef(run.id, run.project_id, run.owner_id),
                        agent=ENGINE,
                        type="retry.scheduled",
                        stage=run.current_stage,
                        message=f"Attempt {job.attempts} of {job.max_attempts} failed "
                        f"({type(exc).__name__}); retrying",
                        payload={"error": message[:500]},
                    )
        else:
            await self.fail_run(job.run_id, public_error(exc), job.attempts)

    async def _heartbeat(self, job_id: int, worker_id: str) -> None:
        while True:
            await asyncio.sleep(jobs.LEASE_SECONDS / 3)
            await jobs.heartbeat(self.db, job_id, worker_id)
