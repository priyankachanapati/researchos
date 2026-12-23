"""Energy and cost summary of a project (approved architecture §14), computed from the record.

Every number is labelled: tokens, latency, durations and sandbox CPU/memory are **measured**;
local-compute energy and CO2e are **estimated** by CodeCarbon (method attached); LLM-call energy
is **not estimated** (decision 2026-12-23). Recommendations are derived from these numbers only.
"""

import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import EnergyMeasurement, Execution, LLMCall, StageExecution, WorkflowRun

STAGE_ORDER = [
    "planning",
    "literature",
    "synthesis",
    "gaps",
    "experiment_design",
    "coding",
    "results",
    "report",
]


def _stage_value(v: Any) -> str:
    return str(getattr(v, "value", v) or "unassigned")


async def project_summary(s: AsyncSession, project_id: uuid.UUID, token_budget: int | None) -> dict[str, Any]:
    stage_of: dict[uuid.UUID, str] = {
        sid: _stage_value(st)
        for sid, st in (
            await s.execute(
                select(StageExecution.id, StageExecution.stage).where(StageExecution.project_id == project_id)
            )
        ).all()
    }
    calls = (await s.scalars(select(LLMCall).where(LLMCall.project_id == project_id))).all()
    runs = (
        await s.scalars(
            select(WorkflowRun).where(WorkflowRun.project_id == project_id).order_by(WorkflowRun.created_at)
        )
    ).all()
    measurements = (
        await s.scalars(select(EnergyMeasurement).where(EnergyMeasurement.project_id == project_id))
    ).all()
    executions = (await s.scalars(select(Execution).where(Execution.project_id == project_id))).all()

    def blank() -> dict[str, Any]:
        return {"calls": 0, "errors": 0, "input_tokens": 0, "output_tokens": 0, "latency_ms": 0}

    by_stage: dict[str, dict[str, Any]] = defaultdict(blank)
    by_model: dict[str, dict[str, Any]] = defaultdict(blank)
    by_run: dict[str, dict[str, Any]] = defaultdict(blank)
    repair_tokens = 0
    error_kinds: dict[str, int] = defaultdict(int)
    for c in calls:
        tokens_in, tokens_out = c.input_tokens or 0, c.output_tokens or 0
        stage = stage_of.get(c.stage_execution_id, "unassigned") if c.stage_execution_id else "unassigned"
        for bucket in (by_stage[stage], by_model[f"{c.provider}/{c.model}"], by_run[str(c.run_id)]):
            bucket["calls"] += 1
            bucket["errors"] += int(c.status != "ok")
            bucket["input_tokens"] += tokens_in
            bucket["output_tokens"] += tokens_out
            bucket["latency_ms"] += c.latency_ms or 0
        if c.purpose.startswith("repair"):
            repair_tokens += tokens_in + tokens_out
        if c.status != "ok":
            kind = (c.error or c.status).split(":")[0].strip()[:40]  # e.g. http_413, rate_limited
            error_kinds[f"{c.provider} {kind}"] += 1

    energy_by_stage: dict[str, dict[str, float]] = defaultdict(
        lambda: {"energy_kwh": 0.0, "emissions_kg": 0.0, "duration_s": 0.0}
    )
    methods = sorted({m.method for m in measurements})
    for m in measurements:
        job_stages = m.stages or ["unassigned"]
        share = 1 / len(job_stages)  # a job that ran several stages is split evenly between them
        for st in job_stages:
            e = energy_by_stage[st]
            e["energy_kwh"] += (m.energy_kwh or 0) * share
            e["emissions_kg"] += (m.emissions_kg or 0) * share
            e["duration_s"] += m.duration_s * share

    total_tokens = sum(b["input_tokens"] + b["output_tokens"] for b in by_stage.values())
    stages = [
        {
            "stage": st,
            **by_stage.get(st, blank()),
            "tokens": by_stage[st]["input_tokens"] + by_stage[st]["output_tokens"] if st in by_stage else 0,
            "token_share": (
                (by_stage[st]["input_tokens"] + by_stage[st]["output_tokens"]) / total_tokens
                if total_tokens and st in by_stage
                else 0.0
            ),
            "local_energy_kwh": energy_by_stage[st]["energy_kwh"] if st in energy_by_stage else None,
            "local_emissions_kg": energy_by_stage[st]["emissions_kg"] if st in energy_by_stage else None,
            "local_duration_s": energy_by_stage[st]["duration_s"] if st in energy_by_stage else None,
        }
        for st in [*STAGE_ORDER, "unassigned"]
        if st in by_stage or st in energy_by_stage
    ]
    sandbox = [
        {
            "kind": e.kind,
            "status": e.status,
            "duration_ms": e.duration_ms,
            "cpu_seconds": e.cpu_seconds,
            "peak_mem_mb": e.peak_mem_mb,
            "provider": e.provider,
            "created_at": e.created_at.isoformat(),
        }
        for e in sorted(executions, key=lambda x: x.created_at)
    ]
    run_rows = [
        {
            "run_id": str(r.id),
            "status": getattr(r.status, "value", r.status),
            "created_at": r.created_at.isoformat(),
            "tokens": by_run[str(r.id)]["input_tokens"] + by_run[str(r.id)]["output_tokens"]
            if str(r.id) in by_run
            else 0,
            "calls": by_run[str(r.id)]["calls"] if str(r.id) in by_run else 0,
        }
        for r in runs
    ]
    totals = {
        "calls": len(calls),
        "errors": sum(1 for c in calls if c.status != "ok"),
        "input_tokens": sum(b["input_tokens"] for b in by_stage.values()),
        "output_tokens": sum(b["output_tokens"] for b in by_stage.values()),
        "latency_ms": sum(b["latency_ms"] for b in by_stage.values()),
        "local_energy_kwh": sum(m.energy_kwh or 0 for m in measurements) if measurements else None,
        "local_emissions_kg": sum(m.emissions_kg or 0 for m in measurements) if measurements else None,
        "measured_jobs": len(measurements),
        "sandbox_cpu_seconds": sum(e.cpu_seconds or 0 for e in executions if e.cpu_seconds is not None)
        or None,
    }
    return {
        "totals": totals,
        "stages": stages,
        "models": [{"model": k, **v} for k, v in sorted(by_model.items(), key=lambda kv: -kv[1]["calls"])],
        "runs": run_rows,
        "sandbox": sandbox,
        "methods": {
            "tokens": "Measured: provider usage fields of each response (llm_calls).",
            "latency": "Measured: wall clock per model call.",
            "local_energy": (
                "Estimated by CodeCarbon for the worker process per job; " + "; ".join(methods)
                if methods
                else "Not measured yet (no worker job has run with energy tracking)."
            ),
            "llm_energy": "Not estimated: providers do not report it, and the available estimators do not "
            "cover the models used (decision 2026-12-23).",
            "sandbox": "Measured inside the sandbox with getrusage (CPU time, peak memory) for runs since Phase 9.",
        },
        "recommendations": recommendations(
            stages, by_model, totals, repair_tokens, error_kinds, token_budget, run_rows
        ),
    }


def recommendations(
    stages: list[dict[str, Any]],
    by_model: dict[str, dict[str, Any]],
    totals: dict[str, Any],
    repair_tokens: int,
    error_kinds: dict[str, int],
    token_budget: int | None,
    runs: list[dict[str, Any]],
) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    total = totals["input_tokens"] + totals["output_tokens"]
    if not total:
        return out
    top = max(stages, key=lambda s: s["tokens"])
    if top["token_share"] >= 0.4:
        out.append(
            {
                "kind": "tokens",
                "text": f"The {top['stage'].replace('_', ' ')} stage used {top['token_share']:.0%} of this project's "
                f"model tokens ({top['tokens']:,} of {total:,}). It is the first place to save: fewer papers, "
                "shorter passages or a smaller model for extraction.",
            }
        )
    if repair_tokens / total >= 0.15:
        out.append(
            {
                "kind": "repairs",
                "text": f"Rule repairs used {repair_tokens / total:.0%} of tokens ({repair_tokens:,}). Repeated "
                "violations of the same rule suggest tightening that agent's prompt.",
            }
        )
    if totals["errors"]:
        worst = max(error_kinds.items(), key=lambda kv: kv[1])
        out.append(
            {
                "kind": "errors",
                "text": f"{totals['errors']} of {totals['calls']} model calls failed and were retried or fell back; "
                f"most often {worst[0]!r} ({worst[1]}×). Failed calls cost latency even when they use no tokens.",
            }
        )
    if len(by_model) > 1:
        primary = max(by_model.items(), key=lambda kv: kv[1]["calls"])
        others = sum(v["calls"] for k, v in by_model.items() if k != primary[0])
        out.append(
            {
                "kind": "routing",
                "text": f"{others} of {totals['calls']} calls were not answered by {primary[0]} (fallback or other "
                "models). Check the errors above before changing the primary model.",
            }
        )
    if token_budget:
        heaviest = max(runs, key=lambda r: r["tokens"], default=None)
        if heaviest and heaviest["tokens"] >= 0.5 * token_budget:
            out.append(
                {
                    "kind": "budget",
                    "text": f"The heaviest run used {heaviest['tokens']:,} tokens, "
                    f"{heaviest['tokens'] / token_budget:.0%} of the per-run budget ({token_budget:,}).",
                }
            )
    return out
