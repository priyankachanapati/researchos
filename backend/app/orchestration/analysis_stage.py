"""Results analysis stage (Phase 7).

Successful full run → validated results.json → deterministic statistics
(`app.analysis.statistics`) → RES-007 on the statistics → Results Analysis agent interprets
them → RES-001…006 (number matching, verdicts, significance claims; repair rounds) →
versioned `result_analyses` row. A failed, timed-out or invalid run is never analysed (RES-004).
"""

import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy import func, select

from app.agents import analysis as analysis_agent
from app.analysis.numbers import collect_values
from app.analysis.statistics import compute_statistics, hypothesis_comparisons, percent_sources
from app.db.models import Execution, Experiment, ExperimentCode, ResearchStage, ResultAnalysis
from app.db.session import Database
from app.experiments.contract import validate_results
from app.llm.client import StructuredLLM
from app.orchestration import store
from app.orchestration.experiment_stage import ExperimentError
from app.orchestration.literature_stage import answered_by, capturing
from app.orchestration.store import RunRef
from app.symbolic.engine import Evaluation, RuleEngine

RESULTS = ResearchStage.results


async def run_analysis(
    *,
    db: Database,
    llm: StructuredLLM,
    rules: RuleEngine,
    ref: RunRef,
    stage_id: uuid.UUID,
    execution_id: uuid.UUID,
    on_repair: Callable[[int, list[Evaluation]], Awaitable[None]] | None = None,
) -> ResultAnalysis:
    async with db.system_transaction() as s:
        execution = await s.get(Execution, execution_id)
        code = await s.get(ExperimentCode, execution.code_id) if execution else None
        exp = await s.get(Experiment, code.experiment_id) if code else None
    if execution is None or exp is None:
        raise ExperimentError("The experiment run to analyse is missing.")
    design = exp.content
    if execution.kind != "full" or execution.status != "succeeded" or not execution.results:
        raise ExperimentError(
            f"Only a successful full run can be analysed (this run: {execution.kind}, {execution.status})."
        )
    problems = validate_results(execution.results, design)
    if problems:
        raise ExperimentError("results.json no longer matches the design: " + "; ".join(problems[:3]))

    statistics = compute_statistics(design, execution.results)
    stat_evals = rules.evaluate("result_statistics", statistics, {})
    mapping = hypothesis_comparisons(design, statistics)
    allowed = collect_values(execution.results)
    collect_values(statistics, allowed)
    collect_values({k: v for k, v in design.items() if k != "repairs"}, allowed)
    n_items = {c["n"] for c in statistics["comparisons"]}
    allowed |= {float(x) for x in n_items} | {
        float(len(statistics["comparisons"])),
        float(len(statistics["treatments"]) + 1),
        float(len(statistics["metrics"])),
        float(len(design.get("hypotheses", []))),
    }
    context = {
        "allowed_numbers": allowed,
        "p_values": [
            p
            for c in statistics["comparisons"]
            for p in (c.get("p_value"), c.get("p_adjusted"))
            if p is not None
        ],
        "comparisons": {c["id"]: c for c in statistics["comparisons"]},
        "mapping": mapping,
        "percent_numbers": percent_sources(statistics, execution.results),
        "execution_status": execution.status,
        "warnings": statistics["warnings"],
    }
    meter, used = capturing(store.make_meter(db, ref, stage_id, RESULTS))
    result = await analysis_agent.run_analysis_agent(
        llm=llm,
        rules=rules,
        meter=meter,
        design=design,
        statistics=statistics,
        mapping=mapping,
        notes=str(execution.results.get("notes") or ""),
        context=context,
        on_repair=on_repair,
    )
    async with db.system_transaction(actor_type="agent", actor_id=analysis_agent.AGENT) as s:
        version = (
            int(
                await s.scalar(
                    select(func.coalesce(func.max(ResultAnalysis.version), 0)).where(
                        ResultAnalysis.project_id == ref.project_id
                    )
                )
                or 0
            )
            + 1
        )
        row = ResultAnalysis(
            project_id=ref.project_id,
            owner_id=ref.owner_id,
            run_id=ref.run_id,
            execution_id=execution.id,
            experiment_id=exp.id,
            version=version,
            statistics={**statistics, "hypothesis_comparisons": mapping},
            content={**result.draft.model_dump(mode="json"), "repairs": result.repairs},
            rules_passed=result.passed,
            model=answered_by(used, llm.model),
        )
        s.add(row)
        await s.flush()
        await store.save_evaluations(
            s,
            ref,
            stage_execution_id=stage_id,
            target_type="result_analysis",
            target_id=row.id,
            evaluations=stat_evals + result.evaluations,
        )
    return row
