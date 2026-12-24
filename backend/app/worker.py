"""Agent worker process.

    uv run python -m app.worker

Runs separately from the API (long agent work never blocks HTTP requests). Loop:
reclaim expired leases → claim the next ready job → execute it against the
checkpointed workflow graph → repeat. Safe to run several workers: jobs are claimed with
FOR UPDATE SKIP LOCKED and each run is serialised by its LangGraph thread checkpoint.
"""

import asyncio
import logging
import os
import signal
import socket

from app.core.config import get_settings
from app.db.session import Database, create_engine
from app.energy.tracker import EnergyConfig
from app.orchestration import jobs
from app.orchestration.experiment_stage import build_experiment_toolkit
from app.orchestration.literature_stage import build_toolkit, http_client
from app.orchestration.runner import WorkflowRunner, checkpoint_dsn, llm_from_settings

logger = logging.getLogger("researchos.worker")
POLL_SECONDS = 1.0


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = get_settings()
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    db = Database(create_engine(settings.database_url.get_secret_value()))
    llm = llm_from_settings(settings)
    if llm is None:
        logger.warning(
            "No GROQ_API_KEY or GEMINI_API_KEY set: agent stages will fail with a clear error "
            "until one is configured"
        )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    async with (
        http_client(settings.scholarly_contact_email) as client,
        WorkflowRunner.open(
            db,
            checkpoint_dsn(settings.database_url.get_secret_value()),
            llm=llm,
            literature=(lit := build_toolkit(settings, client)),
            experiments=build_experiment_toolkit(settings, lit.embedder),
            energy=EnergyConfig(settings.energy_tracking, settings.energy_country_iso),
            token_budget=settings.run_token_budget,
            max_plan_changes=settings.max_plan_changes,
        ) as runner,
    ):
        logger.info("worker %s ready (model: %s)", worker_id, getattr(llm, "model", "none"))
        if not settings.agents_enabled:
            logger.warning("AGENTS_ENABLED=false: the worker will not claim jobs")
        while not stop.is_set():
            reclaimed = await jobs.reclaim_stale(db)
            if reclaimed:
                logger.warning("reclaimed jobs with expired leases: %s", reclaimed)
            # kill switch: AGENTS_ENABLED=false leaves queued jobs untouched until it is switched back on
            job = await jobs.claim(db, worker_id) if settings.agents_enabled else None
            if job is None:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
                except TimeoutError:
                    pass
                continue
            logger.info(
                "processing job %s (%s) for run %s, attempt %s", job.id, job.kind, job.run_id, job.attempts
            )
            await runner.handle(job, worker_id)
    await db.dispose()


if __name__ == "__main__":
    asyncio.run(main())
