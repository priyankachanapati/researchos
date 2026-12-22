"""Durable job queue in Postgres (no Redis — approved architecture §19).

- enqueue():  insert a job (inside the caller's transaction, so it commits with the run)
- claim():    atomically take the oldest ready job with FOR UPDATE SKIP LOCKED and a lease
- heartbeat(): extend the lease while a long job runs
- reclaim_stale(): requeue jobs whose lease expired (worker crashed) — crash recovery
- complete() / retry_or_fail(): finish, or requeue with exponential backoff
"""

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Job
from app.db.session import Database

LEASE_SECONDS = 300
BACKOFF_BASE_SECONDS = 10


async def enqueue(
    s: AsyncSession,
    *,
    kind: str,
    run_id: uuid.UUID | None,
    payload: dict[str, Any] | None = None,
    delay_seconds: int = 0,
    max_attempts: int = 3,
) -> Job:
    job = Job(kind=kind, run_id=run_id, payload=payload or {}, max_attempts=max_attempts)
    if delay_seconds:
        job.run_after = (await s.scalar(text("select now()"))) + timedelta(seconds=delay_seconds)
    s.add(job)
    await s.flush()
    await s.refresh(job)
    return job


async def claim(
    db: Database, worker_id: str, lease_seconds: int = LEASE_SECONDS, *, run_id: uuid.UUID | None = None
) -> Job | None:
    """`run_id` restricts claiming to one run (used by tests and for targeted debugging)."""
    async with db.system_transaction(actor_id=worker_id) as s:
        row = (
            await s.execute(
                text(
                    """
                    update public.jobs j
                       set status = 'running', locked_by = :w, attempts = j.attempts + 1,
                           locked_until = now() + make_interval(secs => :lease)
                     where j.id = (
                           select id from public.jobs
                            where status = 'queued' and run_after <= now()
                              and (cast(:run_id as uuid) is null or run_id = cast(:run_id as uuid))
                            order by run_after, id
                            for update skip locked
                            limit 1)
                    returning j.id
                    """
                ),
                {"w": worker_id, "lease": lease_seconds, "run_id": str(run_id) if run_id else None},
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        return await s.get(Job, row)


async def heartbeat(db: Database, job_id: int, worker_id: str, lease_seconds: int = LEASE_SECONDS) -> None:
    async with db.system_transaction(actor_id=worker_id) as s:
        await s.execute(
            text(
                "update public.jobs set locked_until = now() + make_interval(secs => :lease) "
                "where id = :id and locked_by = :w and status = 'running'"
            ),
            {"id": job_id, "w": worker_id, "lease": lease_seconds},
        )


async def reclaim_stale(db: Database) -> list[int]:
    async with db.system_transaction(actor_id="job-reaper") as s:
        rows = await s.execute(
            text(
                """update public.jobs set status = 'queued', locked_by = null, locked_until = null,
                          last_error = coalesce(last_error || ' | ', '') || 'lease expired (worker lost)'
                    where status = 'running' and locked_until < now()
                returning id"""
            )
        )
        return [r[0] for r in rows.all()]


async def complete(db: Database, job_id: int) -> None:
    async with db.system_transaction(actor_id="worker") as s:
        await s.execute(
            text("update public.jobs set status = 'succeeded', locked_until = null where id = :id"),
            {"id": job_id},
        )


async def retry_or_fail(db: Database, job: Job, error: str, *, retryable: bool) -> bool:
    """Returns True if the job was requeued."""
    requeue = retryable and job.attempts < job.max_attempts
    delay = BACKOFF_BASE_SECONDS * (2 ** max(job.attempts - 1, 0))
    async with db.system_transaction(actor_id="worker") as s:
        await s.execute(
            text(
                """update public.jobs
                      set status = case when :requeue then 'queued' else 'failed' end,
                          run_after = case when :requeue
                                      then now() + make_interval(secs => :delay) else run_after end,
                          locked_by = null, locked_until = null, last_error = :err
                    where id = :id"""
            ),
            {"requeue": requeue, "delay": delay, "err": error[:2000], "id": job.id},
        )
    return requeue
