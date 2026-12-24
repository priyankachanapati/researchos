"""Repeatability: re-run a project's approved experiment in a fresh sandbox and compare.

    uv run python -m app.evaluation.repeat <project-id>

Takes the latest successful full run of approved code, runs the same files with the same data and
seeds in a new E2B sandbox (network off), stores the run as an `executions` row with
`kind = repeat` and `repeats_execution_id`, and prints the metric-by-metric comparison. Costs one
sandbox run; makes no model calls.
"""

import asyncio
import json
import sys
import uuid

from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import Execution, Experiment, ExperimentCode
from app.db.session import Database, create_engine
from app.evaluation.metrics import compare_results
from app.experiments import datasets as ds
from app.orchestration.experiment_stage import build_experiment_toolkit, classify
from app.rag.models import default_embedder
from app.sandbox.runner import ExecutionRequest


async def repeat(project_id: uuid.UUID) -> dict[str, object]:
    settings = get_settings()
    db = Database(create_engine(settings.database_url.get_secret_value()))
    toolkit = build_experiment_toolkit(settings, lambda: default_embedder(str(settings.model_cache_dir)))
    if toolkit.runner is None:
        raise SystemExit("E2B_API_KEY is not configured.")
    async with db.system_transaction() as s:
        original = await s.scalar(
            select(Execution)
            .join(ExperimentCode, ExperimentCode.id == Execution.code_id)
            .where(
                Execution.project_id == project_id,
                Execution.kind == "full",
                Execution.status == "succeeded",
                ExperimentCode.status == "approved",
            )
            .order_by(Execution.created_at.desc())
            .limit(1)
        )
        if original is None:
            raise SystemExit("No successful full run of approved code to repeat.")
        code = await s.get(ExperimentCode, original.code_id)
        exp = await s.get(Experiment, code.experiment_id) if code else None
    assert code is not None and exp is not None
    design = exp.content
    data = await ds.files_for(
        [d.get("dataset_id", "") for d in design.get("datasets", [])],
        db,
        toolkit.embedder(),
        toolkit.dataset_cache,
    )
    result = await toolkit.runner.run(
        ExecutionRequest(
            files={f["path"]: f["content"] for f in code.files},
            data=data,
            entrypoint=code.entrypoint,
            timeout_s=original.timeout_s,
            smoke=False,
        )
    )
    status, parsed, problems = classify(result, design)
    async with db.system_transaction(actor_type="agent", actor_id="evaluation") as s:
        row = Execution(
            code_id=code.id,
            project_id=project_id,
            owner_id=code.owner_id,
            run_id=None,
            kind="repeat",
            attempt=1,
            status=status,
            exit_code=result.exit_code,
            stdout_tail=result.stdout,
            stderr_tail=result.stderr,
            results=parsed if status == "succeeded" else None,
            problems=problems,
            sandbox_id=result.sandbox_id,
            provider=result.provider,
            duration_ms=result.duration_ms,
            timeout_s=original.timeout_s,
            cpu_seconds=result.cpu_seconds,
            peak_mem_mb=result.peak_mem_mb,
            repeats_execution_id=original.id,
        )
        s.add(row)
    comparison = (
        compare_results(original.results or {}, parsed or {})
        if status == "succeeded"
        else {"reproduced": False}
    )
    return {"status": status, "problems": problems, **comparison}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(repeat(uuid.UUID(sys.argv[1]))), indent=2))
