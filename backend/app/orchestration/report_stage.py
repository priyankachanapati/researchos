"""Report stage (Phase 8).

Results analysis → report context (deterministic facts) → Report agent writes the prose, citing
papers by key → REP-001…007 (citations, numbers, sections, significance, novelty; repair rounds) →
references rendered from metadata → versioned `reports` row awaiting the ◆ final review.
"""

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import func, select

from app.agents import report as report_agent
from app.agents.attribution import judge_attributions
from app.analysis.numbers import collect_values
from app.db.models import Report, ResearchStage
from app.db.session import Database
from app.llm.client import StructuredLLM
from app.orchestration import store
from app.orchestration.literature_stage import answered_by, capturing
from app.orchestration.store import RunRef
from app.reports.context import build_context
from app.reports.references import build_references
from app.symbolic.engine import Evaluation, RuleEngine

REPORT = ResearchStage.report


def rule_context(ctx: dict[str, Any]) -> dict[str, Any]:
    """What the REP checks need: allowed numbers, p-values, comparisons, known keys."""
    stats = ctx["analysis"]["statistics"]
    allowed = collect_values(stats)
    collect_values(ctx["design"], allowed)
    collect_values(ctx["analysis"]["interpretation"], allowed)
    collect_values([p.get("year") for p in ctx["papers"].values()], allowed)
    collect_values(
        [ctx["execution"], ctx.get("run_seed"), ctx.get("design_version"), ctx["code"]["version"]], allowed
    )
    collect_values(ctx.get("question", ""), allowed)
    collect_values(ctx.get("objectives", []), allowed)
    collect_values([c["text"] for c in ctx.get("claims", [])], allowed)
    if ctx.get("gap"):
        collect_values([ctx["gap"]["title"], ctx["gap"]["description"], ctx["gap"]["rationale"]], allowed)
    allowed |= {
        float(len(ctx["papers"])),
        float(len(ctx["databases"])),
        float(len(ctx.get("claims", []))),
        float(len(stats.get("comparisons", []))),
        float(len(stats.get("treatments", [])) + 1),
        float(len(stats.get("metrics", []))),
        float(len(ctx["design"].get("hypotheses", []))),
        float(ctx["analysis"]["version"]),
    }
    duration = ctx["execution"].get("duration_ms")
    if duration:
        allowed.add(duration / 1000)
    pct = {stats.get("confidence_level", 0.95)}
    for c in stats.get("comparisons", []):
        pct |= {c[k] for k in ("control_mean", "treatment_mean", "mean_difference") if c.get(k) is not None}
    for d in stats.get("descriptives", []):
        if d.get("mean") is not None:
            pct.add(d["mean"])
    gap_keys = sorted({e["paper"] for e in (ctx.get("gap") or {}).get("evidence", [])})
    return {
        "allowed_numbers": allowed,
        "percent_numbers": pct,
        "p_values": [
            p
            for c in stats.get("comparisons", [])
            for p in (c.get("p_value"), c.get("p_adjusted"))
            if p is not None
        ],
        "comparisons": {c["id"]: c for c in stats.get("comparisons", [])},
        "significant_terms": [
            h
            for h, ids in stats.get("hypothesis_comparisons", {}).items()
            if any(c["id"] in ids and c.get("significant") for c in stats.get("comparisons", []))
        ],
        "paper_keys": list(ctx["papers"]),
        "gap_paper_keys": gap_keys,
        "analysis_rules_passed": ctx["analysis"]["rules_passed"],
    }


async def run_report(
    *,
    db: Database,
    llm: StructuredLLM,
    rules: RuleEngine,
    ref: RunRef,
    stage_id: uuid.UUID,
    analysis_id: uuid.UUID,
    feedback: str | None = None,
    previous_id: uuid.UUID | None = None,
    on_repair: Callable[[int, list[Evaluation]], Awaitable[None]] | None = None,
) -> Report:
    ctx = await build_context(db, ref.project_id, analysis_id)
    previous = None
    if previous_id is not None:
        async with db.system_transaction() as s:
            prev = await s.get(Report, previous_id)
        if prev is not None:
            previous = report_agent.ReportDraft.model_validate(
                {k: v for k, v in prev.content.items() if k in report_agent.ReportDraft.model_fields}
            )
    meter, used = capturing(store.make_meter(db, ref, stage_id, REPORT))

    async def judge(draft: report_agent.ReportDraft) -> list[dict[str, Any]] | None:
        return await judge_attributions(llm=llm, meter=meter, texts=report_agent.report_texts(draft), ctx=ctx)

    result = await report_agent.run_report_agent(
        llm=llm,
        rules=rules,
        meter=meter,
        context=ctx,
        rule_context=rule_context(ctx),
        feedback=feedback,
        previous=previous,
        on_repair=on_repair,
        judge=judge,
    )
    content = result.draft.model_dump(mode="json")
    references, _numbers = build_references(report_agent.report_texts(result.draft).values(), ctx["papers"])
    async with db.system_transaction(actor_type="agent", actor_id=report_agent.AGENT) as s:
        version = (
            int(
                await s.scalar(
                    select(func.coalesce(func.max(Report.version), 0)).where(
                        Report.project_id == ref.project_id
                    )
                )
                or 0
            )
            + 1
        )
        row = Report(
            project_id=ref.project_id,
            owner_id=ref.owner_id,
            run_id=ref.run_id,
            analysis_id=analysis_id,
            version=version,
            content={**content, "repairs": result.repairs},
            references_list=references,
            context=ctx,
            rules_passed=result.passed,
            revision_feedback=feedback,
            model=answered_by(used, llm.model),
        )
        s.add(row)
        await s.flush()
        await store.save_evaluations(
            s,
            ref,
            stage_execution_id=stage_id,
            target_type="report",
            target_id=row.id,
            evaluations=result.evaluations,
        )
    return row
