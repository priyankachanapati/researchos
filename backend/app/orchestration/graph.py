"""The research workflow as a LangGraph state machine (Phases 3–7).

    START ─▶ plan → review ◆ → approve_plan → literature → synthesis → gaps → gap_review ◆
             → select_gap → design → design_review ◆ → coding → code_review ◆ → execute
             → analyse → report → report_review ◆ → END
    ◆ gates: approve → next stage · request changes → redo that stage with feedback ·
             reject → close → END.
    A run may also start at literature, gaps, design, coding or analysis when the earlier
    artifacts exist for the current question.

`review` calls LangGraph's `interrupt()`: the run is checkpointed in Postgres and the worker
job ends, so nothing waits in memory while a human decides. The decision arrives later as a
`run.resume` job carrying `Command(resume=decision)`.

Idempotency: on resume LangGraph re-executes an interrupted node from its beginning, so
every side effect before `interrupt()` is written to be safe to repeat (get-or-create).
State holds only ids; all artifacts live in Postgres, versioned.
"""

import uuid
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from sqlalchemy import func, select, update

from app.agents.planning import AGENT as PLANNING_AGENT
from app.agents.planning import ResearchPlanDraft, run_planning_agent
from app.controller import review as controller
from app.controller.snapshot import review_snapshot
from app.db.models import Approval as ApprovalRow
from app.db.models import (
    ApprovalGate,
    ApprovalStatus,
    Claim,
    Experiment,
    ExperimentCode,
    GapSet,
    LLMCall,
    ProjectStatus,
    Report,
    ResearchGap,
    ResearchPlan,
    ResearchStage,
    RunStatus,
    StageExecution,
    StageStatus,
)
from app.db.session import Database
from app.llm.client import LLMNotConfiguredError, StructuredLLM
from app.orchestration import store
from app.orchestration.analysis_stage import run_analysis
from app.orchestration.errors import public_error
from app.orchestration.experiment_stage import (
    ExperimentError,
    ExperimentToolkit,
    run_coding,
    run_design,
    run_execution,
)
from app.orchestration.gaps_stage import run_gaps
from app.orchestration.literature_stage import LiteratureToolkit, run_literature, run_synthesis
from app.orchestration.report_stage import run_report
from app.orchestration.store import RunRef
from app.symbolic.engine import Evaluation, RuleEngine

ENGINE = "workflow-engine"
STAGE = ResearchStage.planning
LIT_STAGE = ResearchStage.literature
SYN_STAGE = ResearchStage.synthesis
LIT_AGENT = "literature-agent"
SYN_AGENT = "synthesis-agent"
GAP_STAGE = ResearchStage.gaps
GAP_AGENT = "gap-agent"
DESIGN_STAGE = ResearchStage.experiment_design
CODING_STAGE = ResearchStage.coding
DESIGN_AGENT = "design-agent"
CODING_AGENT = "coding-agent"
RESULTS_STAGE = ResearchStage.results
ANALYSIS_AGENT = "analysis-agent"
REPORT_STAGE = ResearchStage.report
REPORT_AGENT = "report-agent"


class BudgetExceededError(ValueError):
    """The run used its token budget (permanent: the run stops with the reason)."""


class WorkflowState(TypedDict, total=False):
    run_id: str
    project_id: str
    owner_id: str
    plan_id: str | None
    revision_feedback: str | None
    decision: dict[str, Any] | None
    start_from: str | None  # "planning" (default), "literature" or "gaps"
    approved_plan_id: str | None
    synthesis_id: str | None
    gap_set_id: str | None
    gap_feedback: str | None
    close_reason: str | None
    selected_gap_id: str | None
    experiment_id: str | None
    design_feedback: str | None
    code_id: str | None
    code_feedback: str | None
    execution_id: str | None
    analysis_id: str | None
    report_id: str | None
    report_feedback: str | None
    plan_change_reasons: list[str] | None
    plan_change_findings: list[str] | None
    proposed_plan_id: str | None
    plan_change_feedback: str | None
    plan_changes: int | None


@dataclass
class Deps:
    db: Database
    llm: StructuredLLM | None
    rules: RuleEngine
    literature: "LiteratureToolkit | None" = None
    experiments: "ExperimentToolkit | None" = None
    token_budget: int | None = None  # tokens per run (BUDGET-001)
    max_plan_changes: int = 2  # controller plan-change proposals per run; 0 = findings only


def _ref(state: WorkflowState) -> RunRef:
    return RunRef(uuid.UUID(state["run_id"]), uuid.UUID(state["project_id"]), state["owner_id"])


def build_graph(deps: Deps) -> StateGraph:  # type: ignore[type-arg]
    db = deps.db

    async def plan_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        if deps.llm is None:
            raise LLMNotConfiguredError(
                "No model credentials are configured (GROQ_API_KEY or GEMINI_API_KEY)."
            )
        previous_id = state.get("plan_id")
        feedback = state.get("revision_feedback")
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            project, question = await store.project_context(s, ref.project_id)
            if question is None:
                raise ValueError("The project has no research question.")
            previous = await s.get(ResearchPlan, uuid.UUID(previous_id)) if previous_id else None
            stage_exec = await store.start_stage(s, ref, STAGE)
            await store.set_run(s, ref.run_id, status=RunStatus.running, current_stage=STAGE)
            await store.set_project_workflow(s, ref.project_id, ProjectStatus.active, STAGE)
            await store.emit(
                s,
                ref,
                agent=PLANNING_AGENT,
                type="stage.started",
                stage=STAGE,
                message="Revising the research plan with your feedback"
                if feedback
                else "Drafting the research plan",
                payload={"attempt": stage_exec.attempt, "question_version": question.version},
            )
            domain, context, question_text = project.domain, project.description, question.text
            stage_id = stage_exec.id

        async def on_repair(attempt: int, violations: list[Evaluation]) -> None:
            async with db.system_transaction(actor_type="agent", actor_id=PLANNING_AGENT) as s:
                await store.emit(
                    s,
                    ref,
                    agent=PLANNING_AGENT,
                    type="rules.repair",
                    stage=STAGE,
                    message=f"Symbolic checks failed ({', '.join(v.rule.id for v in violations)}); "
                    "repairing the draft",
                    payload={"attempt": attempt, "violations": [v.to_dict() for v in violations]},
                )

        try:
            result = await run_planning_agent(
                llm=deps.llm,
                rules=deps.rules,
                meter=store.make_meter(db, ref, stage_id, STAGE),
                question=question_text,
                context=context,
                domain=domain,
                revision_feedback=feedback,
                previous_plan=ResearchPlanDraft.model_validate(previous.content) if previous else None,
                on_repair=on_repair,
            )
        except Exception as exc:
            async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
                await store.finish_stage(s, stage_id, StageStatus.failed, error=public_error(exc))
                await store.emit(
                    s,
                    ref,
                    agent=PLANNING_AGENT,
                    type="stage.failed",
                    stage=STAGE,
                    message=f"Planning failed: {exc}",
                )
            raise

        async with db.system_transaction(actor_type="agent", actor_id=PLANNING_AGENT) as s:
            plan = await store.save_plan(
                s,
                ref,
                content=result.plan.model_dump(mode="json"),
                rules_passed=result.passed,
                author_type="agent",
                author_id=PLANNING_AGENT,
                based_on=previous.id if previous else None,
                revision_feedback=feedback,
            )
            await store.save_evaluations(
                s,
                ref,
                stage_execution_id=stage_id,
                target_type="research_plan",
                target_id=plan.id,
                evaluations=result.evaluations,
            )
            await store.finish_stage(
                s, stage_id, StageStatus.waiting_approval, output_type="research_plan", output_id=plan.id
            )
            failed = [e for e in result.evaluations if not e.passed]
            await store.emit(
                s,
                ref,
                agent=PLANNING_AGENT,
                type="plan.created",
                stage=STAGE,
                message=f"Plan v{plan.version}: {len(result.plan.objectives)} objectives, "
                f"{len(result.plan.stages)} stages, {len(result.plan.search_queries)} search queries · "
                + ("all checks passed" if not failed else f"{len(failed)} check(s) flagged"),
                payload={
                    "plan_id": str(plan.id),
                    "version": plan.version,
                    "attempts": result.attempts,
                    "repairs": result.repairs,
                    "rules_passed": result.passed,
                },
            )
        return {"plan_id": str(plan.id), "revision_feedback": None, "decision": None}

    async def review_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        plan_id = uuid.UUID(str(state["plan_id"]))
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            plan = await s.get(ResearchPlan, plan_id)
            assert plan is not None
            failing = await store.failing_rules(s, plan_id)
            content = ResearchPlanDraft.model_validate(plan.content)
            approval, created = await store.get_or_create_approval(
                s,
                ref,
                gate=ApprovalGate.plan,
                target_type="research_plan",
                target_id=plan_id,
                target_version=plan.version,
                summary={
                    "title": content.title,
                    "objectives": len(content.objectives),
                    "stages": len(content.stages),
                    "search_queries": len(content.search_queries),
                    "failing_rules": failing,
                    "rules_passed": plan.rules_passed,
                },
            )
            if approval.status == ApprovalStatus.pending:
                await store.set_run(s, ref.run_id, status=RunStatus.waiting_approval, current_stage=STAGE)
            if created:
                await store.emit(
                    s,
                    ref,
                    agent=ENGINE,
                    type="approval.requested",
                    stage=STAGE,
                    message=f"Waiting for your approval of plan v{plan.version}",
                    payload={"approval_id": str(approval.id), "gate": "plan", "failing_rules": failing},
                )

        decision: dict[str, Any] = interrupt({"approval_id": str(approval.id), "gate": "plan"})

        kind = decision["decision"]
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            stage_exec = await s.scalar(
                select(StageExecution).where(StageExecution.output_id == plan_id).limit(1)
            )
            if kind == "request_revision":
                await s.execute(
                    update(ResearchPlan).where(ResearchPlan.id == plan_id).values(status="superseded")
                )
                if stage_exec is not None:
                    await store.finish_stage(s, stage_exec.id, StageStatus.superseded)
            elif kind == "reject":
                await s.execute(
                    update(ResearchPlan).where(ResearchPlan.id == plan_id).values(status="rejected")
                )
                if stage_exec is not None:
                    await store.finish_stage(
                        s, stage_exec.id, StageStatus.failed, error="Plan rejected by researcher"
                    )
            await store.emit(
                s,
                ref,
                agent=ENGINE,
                type="approval.decided",
                stage=STAGE,
                message={
                    "approve": "You approved the plan",
                    "reject": "You rejected the plan",
                    "request_revision": "You requested a revision",
                }[kind],
                payload={"decision": kind, "feedback": decision.get("feedback")},
            )
        return {
            "decision": decision,
            "revision_feedback": decision.get("feedback") if kind == "request_revision" else None,
        }

    async def approve_plan_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        decision = state.get("decision") or {}
        approved_id = uuid.UUID(str(decision.get("approved_plan_id") or state["plan_id"]))
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            await s.execute(
                update(ResearchPlan)
                .where(
                    ResearchPlan.project_id == ref.project_id,
                    ResearchPlan.status.in_(["pending_approval", "approved"]),
                    ResearchPlan.id != approved_id,
                )
                .values(status="superseded")
            )
            await s.execute(
                update(ResearchPlan).where(ResearchPlan.id == approved_id).values(status="approved")
            )
            stage_exec = await s.scalar(
                select(StageExecution)
                .where(StageExecution.run_id == ref.run_id, StageExecution.stage == STAGE)
                .order_by(StageExecution.attempt.desc())
                .limit(1)
            )
            if stage_exec is not None:
                await store.finish_stage(
                    s,
                    stage_exec.id,
                    StageStatus.succeeded,
                    output_type="research_plan",
                    output_id=approved_id,
                )
            await store.set_run(s, ref.run_id, status=RunStatus.running, completed_through=STAGE)
            await store.emit(
                s,
                ref,
                agent=ENGINE,
                type="plan.approved",
                stage=STAGE,
                message="Plan approved. Starting the literature review.",
                payload={"approved_plan_id": str(approved_id)},
            )
        return {"approved_plan_id": str(approved_id)}

    async def _begin(ref: RunRef, stage: ResearchStage, agent: str, message: str) -> uuid.UUID:
        if deps.token_budget:
            await check_budget(ref, stage)
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            stage_exec = await store.start_stage(s, ref, stage)
            await store.set_run(s, ref.run_id, status=RunStatus.running, current_stage=stage)
            await store.set_project_workflow(s, ref.project_id, ProjectStatus.active, stage)
            await store.emit(
                s,
                ref,
                agent=agent,
                type="stage.started",
                stage=stage,
                message=message,
                payload={"attempt": stage_exec.attempt},
            )
            return stage_exec.id

    async def check_budget(ref: RunRef, stage: ResearchStage) -> None:
        """BUDGET-001: a stage does not start once the run has used its token budget."""
        async with db.system_transaction() as s:
            used = int(
                await s.scalar(
                    select(
                        func.coalesce(
                            func.sum(
                                func.coalesce(LLMCall.input_tokens, 0)
                                + func.coalesce(LLMCall.output_tokens, 0)
                            ),
                            0,
                        )
                    ).where(LLMCall.run_id == ref.run_id)
                )
                or 0
            )
        evals = deps.rules.evaluate(
            "run_budget", None, {"used": used, "budget": deps.token_budget, "stage": stage.value}
        )
        if any(e.blocking for e in evals):
            async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
                await store.save_evaluations(
                    s,
                    ref,
                    stage_execution_id=None,
                    target_type="run_budget",
                    target_id=ref.run_id,
                    evaluations=evals,
                )
            raise BudgetExceededError(next(e.explanation for e in evals if e.blocking))

    async def _fail(
        ref: RunRef, stage_id: uuid.UUID, stage: ResearchStage, agent: str, exc: Exception
    ) -> None:
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            await store.finish_stage(s, stage_id, StageStatus.failed, error=public_error(exc))
            await store.emit(
                s,
                ref,
                agent=agent,
                type="stage.failed",
                stage=stage,
                message=f"{stage.value.capitalize()} failed: {exc}",
            )

    async def _context(ref: RunRef, state: WorkflowState) -> tuple[ResearchPlanDraft, str]:
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            _project, question = await store.project_context(s, ref.project_id)
            plan = await s.get(ResearchPlan, uuid.UUID(str(state["approved_plan_id"])))
            if plan is None or question is None:
                raise ValueError("The approved plan or the research question is missing.")
            return ResearchPlanDraft.model_validate(plan.content), question.text

    def _require_tools() -> tuple[StructuredLLM, LiteratureToolkit]:
        if deps.llm is None:
            raise LLMNotConfiguredError(
                "No model credentials are configured (GROQ_API_KEY or GEMINI_API_KEY)."
            )
        if deps.literature is None:
            raise ValueError("Literature tools are not configured on this worker.")
        return deps.llm, deps.literature

    async def literature_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        llm, toolkit = _require_tools()
        plan, question = await _context(ref, state)
        stage_id = await _begin(ref, LIT_STAGE, LIT_AGENT, "Searching the literature for the approved plan")
        try:
            await run_literature(
                db=db,
                llm=llm,
                rules=deps.rules,
                toolkit=toolkit,
                ref=ref,
                stage_id=stage_id,
                plan=plan,
                question=question,
            )
        except Exception as exc:
            await _fail(ref, stage_id, LIT_STAGE, LIT_AGENT, exc)
            raise
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            await store.finish_stage(
                s, stage_id, StageStatus.succeeded, output_type="literature_review", output_id=stage_id
            )
            await store.set_run(s, ref.run_id, completed_through=LIT_STAGE)
        return {}

    async def synthesis_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        llm, toolkit = _require_tools()
        plan, question = await _context(ref, state)
        stage_id = await _begin(ref, SYN_STAGE, SYN_AGENT, "Synthesising the evidence into claims")

        async def on_repair(attempt: int, violations: list[Evaluation]) -> None:
            async with db.system_transaction(actor_type="agent", actor_id=SYN_AGENT) as s:
                await store.emit(
                    s,
                    ref,
                    agent=SYN_AGENT,
                    type="rules.repair",
                    stage=SYN_STAGE,
                    message=f"Symbolic checks failed ({', '.join(v.rule.id for v in violations)}); "
                    "repairing the synthesis",
                    payload={"attempt": attempt, "violations": [v.to_dict() for v in violations]},
                )

        try:
            synthesis = await run_synthesis(
                db=db,
                llm=llm,
                rules=deps.rules,
                toolkit=toolkit,
                ref=ref,
                stage_id=stage_id,
                plan=plan,
                question=question,
                on_repair=on_repair,
            )
        except Exception as exc:
            await _fail(ref, stage_id, SYN_STAGE, SYN_AGENT, exc)
            raise
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            claims = int(
                await s.scalar(
                    select(func.count()).select_from(Claim).where(Claim.synthesis_id == synthesis.id)
                )
                or 0
            )
            await store.finish_stage(
                s, stage_id, StageStatus.succeeded, output_type="synthesis", output_id=synthesis.id
            )
            await store.emit(
                s,
                ref,
                agent=SYN_AGENT,
                type="synthesis.created",
                stage=SYN_STAGE,
                message=f"Synthesis v{synthesis.version}: {claims} claims, each linked to evidence"
                + (
                    ""
                    if not synthesis.content.get("actions")
                    else f" · {len(synthesis.content['actions'])} rule fix(es) applied"
                ),
                payload={"synthesis_id": str(synthesis.id), "version": synthesis.version},
            )
            await store.set_run(s, ref.run_id, completed_through=SYN_STAGE)
        return {"synthesis_id": str(synthesis.id)}

    async def gaps_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        llm, toolkit = _require_tools()
        plan, question = await _context(ref, state)
        feedback = state.get("gap_feedback")
        stage_id = await _begin(
            ref,
            GAP_STAGE,
            GAP_AGENT,
            "Revising the research gaps with your feedback" if feedback else "Identifying research gaps",
        )

        async def on_repair(attempt: int, violations: list[Evaluation]) -> None:
            async with db.system_transaction(actor_type="agent", actor_id=GAP_AGENT) as s:
                await store.emit(
                    s,
                    ref,
                    agent=GAP_AGENT,
                    type="rules.repair",
                    stage=GAP_STAGE,
                    message=f"Symbolic checks failed ({', '.join(v.rule.id for v in violations)}); "
                    "repairing the gaps",
                    payload={"attempt": attempt, "violations": [v.to_dict() for v in violations]},
                )

        previous = state.get("gap_set_id")
        try:
            gap_set = await run_gaps(
                db=db,
                llm=llm,
                rules=deps.rules,
                toolkit=toolkit,
                ref=ref,
                stage_id=stage_id,
                plan=plan,
                question=question,
                synthesis_id=uuid.UUID(str(state["synthesis_id"])),
                feedback=feedback,
                previous_set_id=uuid.UUID(previous) if previous and feedback else None,
                on_repair=on_repair,
            )
        except Exception as exc:
            await _fail(ref, stage_id, GAP_STAGE, GAP_AGENT, exc)
            raise
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            gaps = (await s.scalars(select(ResearchGap).where(ResearchGap.gap_set_id == gap_set.id))).all()
            await store.finish_stage(
                s, stage_id, StageStatus.waiting_approval, output_type="gap_set", output_id=gap_set.id
            )
            counts: dict[str, int] = {}
            for g in gaps:
                counts[g.gap_type] = counts.get(g.gap_type, 0) + 1
            await store.emit(
                s,
                ref,
                agent=GAP_AGENT,
                type="gaps.created",
                stage=GAP_STAGE,
                message=f"Gap set v{gap_set.version}: {len(gaps)} gaps ("
                + ", ".join(f"{n} {t.replace('_', ' ')}" for t, n in sorted(counts.items()))
                + ")",
                payload={"gap_set_id": str(gap_set.id), "version": gap_set.version, "types": counts},
            )
        return {"gap_set_id": str(gap_set.id), "gap_feedback": None, "decision": None}

    async def gap_review_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        set_id = uuid.UUID(str(state["gap_set_id"]))
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            gap_set = await s.get(GapSet, set_id)
            assert gap_set is not None
            gaps = (
                await s.scalars(
                    select(ResearchGap).where(ResearchGap.gap_set_id == set_id).order_by(ResearchGap.position)
                )
            ).all()
            approval, created = await store.get_or_create_approval(
                s,
                ref,
                gate=ApprovalGate.gap,
                target_type="gap_set",
                target_id=set_id,
                target_version=gap_set.version,
                summary={
                    "title": f"{len(gaps)} research gaps",
                    "gaps": len(gaps),
                    "types": [g.gap_type for g in gaps],
                    "failing_rules": [],
                },
            )
            if approval.status == ApprovalStatus.pending:
                await store.set_run(s, ref.run_id, status=RunStatus.waiting_approval, current_stage=GAP_STAGE)
            if created:
                await store.emit(
                    s,
                    ref,
                    agent=ENGINE,
                    type="approval.requested",
                    stage=GAP_STAGE,
                    message=f"Waiting for you to choose a research gap (gap set v{gap_set.version})",
                    payload={"approval_id": str(approval.id), "gate": "gap"},
                )

        decision: dict[str, Any] = interrupt({"approval_id": str(approval.id), "gate": "gap"})
        kind = decision["decision"]
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            stage_exec = await s.scalar(
                select(StageExecution).where(StageExecution.output_id == set_id).limit(1)
            )
            if kind == "request_revision":
                await s.execute(update(GapSet).where(GapSet.id == set_id).values(status="superseded"))
                if stage_exec is not None:
                    await store.finish_stage(s, stage_exec.id, StageStatus.superseded)
            elif kind == "reject":
                await s.execute(update(GapSet).where(GapSet.id == set_id).values(status="rejected"))
                if stage_exec is not None:
                    await store.finish_stage(
                        s, stage_exec.id, StageStatus.failed, error="Gaps rejected by researcher"
                    )
            await store.emit(
                s,
                ref,
                agent=ENGINE,
                type="approval.decided",
                stage=GAP_STAGE,
                message={
                    "approve": "You selected a research gap",
                    "reject": "You rejected the gaps",
                    "request_revision": "You asked for revised gaps",
                }[kind],
                payload={
                    "decision": kind,
                    "feedback": decision.get("feedback"),
                    "selected_gap_id": decision.get("selected_gap_id"),
                },
            )
        return {
            "decision": decision,
            "gap_feedback": decision.get("feedback") if kind == "request_revision" else None,
            "close_reason": "gaps" if kind == "reject" else None,
        }

    async def select_gap_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        set_id = uuid.UUID(str(state["gap_set_id"]))
        selected = uuid.UUID(str((state.get("decision") or {})["selected_gap_id"]))
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            await s.execute(
                update(GapSet)
                .where(GapSet.project_id == ref.project_id, GapSet.status == "selected", GapSet.id != set_id)
                .values(status="superseded")
            )
            await s.execute(
                update(GapSet).where(GapSet.id == set_id).values(status="selected", selected_gap_id=selected)
            )
            gap = await s.get(ResearchGap, selected)
            stage_exec = await s.scalar(
                select(StageExecution).where(StageExecution.output_id == set_id).limit(1)
            )
            if stage_exec is not None:
                await store.finish_stage(
                    s, stage_exec.id, StageStatus.succeeded, output_type="gap_set", output_id=set_id
                )
            await store.set_run(s, ref.run_id, completed_through=GAP_STAGE)
            await store.emit(
                s,
                ref,
                agent=ENGINE,
                type="gap.selected",
                stage=GAP_STAGE,
                message=f"Gap selected: {gap.title if gap else selected}. Designing the experiment.",
                payload={"gap_set_id": str(set_id), "selected_gap_id": str(selected)},
            )
        return {"selected_gap_id": str(selected)}

    # ------------------------------------------------------------------ experiments (Phase 6)

    def _require_experiments() -> tuple[StructuredLLM, ExperimentToolkit]:
        if deps.llm is None:
            raise LLMNotConfiguredError(
                "No model credentials are configured (GROQ_API_KEY or GEMINI_API_KEY)."
            )
        if deps.experiments is None:
            raise ValueError("Experiment tools are not configured on this worker.")
        return deps.llm, deps.experiments

    async def _gate(
        ref: RunRef,
        *,
        gate: ApprovalGate,
        stage: ResearchStage,
        target_type: str,
        target_id: uuid.UUID,
        version: int,
        summary: dict[str, Any],
        waiting: str,
    ) -> dict[str, Any]:
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            approval, created = await store.get_or_create_approval(
                s,
                ref,
                gate=gate,
                target_type=target_type,
                target_id=target_id,
                target_version=version,
                summary=summary,
            )
            if approval.status == ApprovalStatus.pending:
                await store.set_run(s, ref.run_id, status=RunStatus.waiting_approval, current_stage=stage)
            if created:
                await store.emit(
                    s,
                    ref,
                    agent=ENGINE,
                    type="approval.requested",
                    stage=stage,
                    message=waiting,
                    payload={"approval_id": str(approval.id), "gate": gate.value},
                )
        decision: dict[str, Any] = interrupt({"approval_id": str(approval.id), "gate": gate.value})
        return decision

    async def _decided(
        ref: RunRef,
        stage: ResearchStage,
        target_id: uuid.UUID,
        model: Any,
        decision: dict[str, Any],
        labels: dict[str, str],
    ) -> None:
        kind = decision["decision"]
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            stage_exec = await s.scalar(
                select(StageExecution).where(StageExecution.output_id == target_id).limit(1)
            )
            if kind == "request_revision":
                await s.execute(update(model).where(model.id == target_id).values(status="superseded"))
                if stage_exec is not None:
                    await store.finish_stage(s, stage_exec.id, StageStatus.superseded)
            elif kind == "reject":
                await s.execute(update(model).where(model.id == target_id).values(status="rejected"))
                if stage_exec is not None:
                    await store.finish_stage(
                        s, stage_exec.id, StageStatus.failed, error="Rejected by researcher"
                    )
            else:
                await s.execute(update(model).where(model.id == target_id).values(status="approved"))
                if stage_exec is not None:
                    await store.finish_stage(s, stage_exec.id, StageStatus.succeeded)
            await store.emit(
                s,
                ref,
                agent=ENGINE,
                type="approval.decided",
                stage=stage,
                message=labels[kind],
                payload={"decision": kind, "feedback": decision.get("feedback")},
            )

    async def design_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        llm, toolkit = _require_experiments()
        plan, question = await _context(ref, state)
        feedback = state.get("design_feedback")
        stage_id = await _begin(
            ref,
            DESIGN_STAGE,
            DESIGN_AGENT,
            "Revising the experiment design with your feedback" if feedback else "Designing the experiment",
        )

        async def on_repair(attempt: int, violations: list[Evaluation]) -> None:
            async with db.system_transaction(actor_type="agent", actor_id=DESIGN_AGENT) as s:
                await store.emit(
                    s,
                    ref,
                    agent=DESIGN_AGENT,
                    type="rules.repair",
                    stage=DESIGN_STAGE,
                    message=f"Symbolic checks failed ({', '.join(v.rule.id for v in violations)}); "
                    "repairing the design",
                    payload={"attempt": attempt, "violations": [v.to_dict() for v in violations]},
                )

        previous = state.get("experiment_id")
        try:
            exp = await run_design(
                db=db,
                llm=llm,
                rules=deps.rules,
                toolkit=toolkit,
                ref=ref,
                stage_id=stage_id,
                plan=plan,
                question=question,
                gap_id=uuid.UUID(str(state["selected_gap_id"])),
                feedback=feedback,
                previous_id=uuid.UUID(previous) if previous and feedback else None,
                on_repair=on_repair,
            )
        except Exception as exc:
            await _fail(ref, stage_id, DESIGN_STAGE, DESIGN_AGENT, exc)
            raise
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            await store.finish_stage(
                s, stage_id, StageStatus.waiting_approval, output_type="experiment", output_id=exp.id
            )
            failing = await store.failing_rules(s, exp.id)
            await store.emit(
                s,
                ref,
                agent=DESIGN_AGENT,
                type="design.created",
                stage=DESIGN_STAGE,
                message=f"Experiment design v{exp.version}: {exp.content.get('title', '')[:90]}"
                + (" · all checks passed" if not failing else f" · {', '.join(failing)} failing"),
                payload={"experiment_id": str(exp.id), "version": exp.version, "failing_rules": failing},
            )
        return {"experiment_id": str(exp.id), "design_feedback": None, "decision": None}

    async def design_review_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        exp_id = uuid.UUID(str(state["experiment_id"]))
        async with db.system_transaction() as s:
            exp = await s.get(Experiment, exp_id)
            assert exp is not None
            failing = await store.failing_rules(s, exp_id)
        decision = await _gate(
            ref,
            gate=ApprovalGate.design,
            stage=DESIGN_STAGE,
            target_type="experiment",
            target_id=exp_id,
            version=exp.version,
            summary={
                "title": exp.content.get("title"),
                "conditions": 1 + len(exp.content.get("treatments", [])),
                "metrics": len(exp.content.get("metrics", [])),
                "failing_rules": failing,
            },
            waiting=f"Waiting for your approval of experiment design v{exp.version}",
        )
        await _decided(
            ref,
            DESIGN_STAGE,
            exp_id,
            Experiment,
            decision,
            {
                "approve": "You approved the experiment design",
                "reject": "You rejected the experiment design",
                "request_revision": "You asked for a revised design",
            },
        )
        kind = decision["decision"]
        if kind == "approve":
            async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
                await s.execute(
                    update(Experiment)
                    .where(
                        Experiment.project_id == ref.project_id,
                        Experiment.status == "approved",
                        Experiment.id != exp_id,
                    )
                    .values(status="superseded")
                )
                await store.set_run(s, ref.run_id, completed_through=DESIGN_STAGE)
        return {
            "decision": decision,
            "design_feedback": decision.get("feedback") if kind == "request_revision" else None,
            "close_reason": "design" if kind == "reject" else None,
        }

    async def coding_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        llm, toolkit = _require_experiments()
        feedback = state.get("code_feedback")
        stage_id = await _begin(
            ref,
            CODING_STAGE,
            CODING_AGENT,
            "Revising the experiment code with your feedback" if feedback else "Writing the experiment code",
        )

        async def emit(type_: str, message: str, payload: dict[str, Any] | None = None) -> None:
            async with db.system_transaction(actor_type="agent", actor_id=CODING_AGENT) as s:
                await store.emit(
                    s,
                    ref,
                    agent=CODING_AGENT,
                    type=type_,
                    stage=CODING_STAGE,
                    message=message,
                    payload=payload or {},
                )

        previous = state.get("code_id")
        try:
            code = await run_coding(
                db=db,
                llm=llm,
                rules=deps.rules,
                toolkit=toolkit,
                ref=ref,
                stage_id=stage_id,
                experiment_id=uuid.UUID(str(state["experiment_id"])),
                emit=emit,
                feedback=feedback,
                previous_code_id=uuid.UUID(previous) if previous and feedback else None,
            )
        except Exception as exc:
            await _fail(ref, stage_id, CODING_STAGE, CODING_AGENT, exc)
            raise
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            await store.finish_stage(
                s,
                stage_id,
                StageStatus.waiting_approval if toolkit.require_code_approval else StageStatus.succeeded,
                output_type="experiment_code",
                output_id=code.id,
            )
            verified = sum(1 for c in code.kb_citations if c.get("verified"))
            await store.emit(
                s,
                ref,
                agent=CODING_AGENT,
                type="code.created",
                stage=CODING_STAGE,
                message=f"Code v{code.version}: {len(code.files)} file(s), {verified} verified documentation "
                "citation(s), " + ("smoke run passed" if code.ready else "did not pass its checks"),
                payload={"code_id": str(code.id), "ready": code.ready, "attempts": len(code.attempts)},
            )
        return {"code_id": str(code.id), "code_feedback": None, "decision": None}

    async def code_review_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        code_id = uuid.UUID(str(state["code_id"]))
        _llm, toolkit = _require_experiments()
        async with db.system_transaction() as s:
            code = await s.get(ExperimentCode, code_id)
            assert code is not None
        if not toolkit.require_code_approval:
            if not code.ready:
                raise ExperimentError(
                    "The generated code did not pass its checks; enable code review to revise it."
                )
            async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
                await s.execute(
                    update(ExperimentCode).where(ExperimentCode.id == code_id).values(status="approved")
                )
                await store.emit(
                    s,
                    ref,
                    agent=ENGINE,
                    type="code.auto_approved",
                    stage=CODING_STAGE,
                    message="Code approval is switched off: running the code that passed its checks",
                )
            return {"decision": {"decision": "approve"}}
        decision = await _gate(
            ref,
            gate=ApprovalGate.code,
            stage=CODING_STAGE,
            target_type="experiment_code",
            target_id=code_id,
            version=code.version,
            summary={
                "title": f"Experiment code v{code.version}",
                "files": len(code.files),
                "ready": code.ready,
                "failing_rules": [
                    c["rule_id"]
                    for c in code.static_checks
                    if not c.get("passed") and c.get("severity") == "error"
                ],
            },
            waiting=f"Waiting for your approval of experiment code v{code.version}",
        )
        await _decided(
            ref,
            CODING_STAGE,
            code_id,
            ExperimentCode,
            decision,
            {
                "approve": "You approved the code",
                "reject": "You rejected the code",
                "request_revision": "You asked for revised code",
            },
        )
        kind = decision["decision"]
        return {
            "decision": decision,
            "code_feedback": decision.get("feedback") if kind == "request_revision" else None,
            "close_reason": "code" if kind == "reject" else None,
        }

    async def execute_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        _llm, toolkit = _require_experiments()
        code_id = uuid.UUID(str(state["code_id"]))
        stage_id = await _begin(
            ref, CODING_STAGE, "sandbox", "Running the experiment in the sandbox (network off)"
        )
        try:
            execution = await run_execution(db=db, toolkit=toolkit, ref=ref, code_id=code_id)
        except Exception as exc:
            await _fail(ref, stage_id, CODING_STAGE, "sandbox", exc)
            raise
        ok = execution.status == "succeeded"
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            await store.finish_stage(
                s,
                stage_id,
                StageStatus.succeeded if ok else StageStatus.failed,
                output_type="execution",
                output_id=execution.id,
                error=None if ok else "; ".join(execution.problems)[:1000],
            )
            await store.emit(
                s,
                ref,
                agent="sandbox",
                type="execution.finished",
                stage=CODING_STAGE,
                message=f"Full run {execution.status} in {round((execution.duration_ms or 0) / 1000)} s"
                + (
                    f": {len(execution.results.get('conditions', []))} result rows"
                    if ok and execution.results
                    else f": {'; '.join(execution.problems)[:200]}"
                ),
                payload={"execution_id": str(execution.id), "status": execution.status},
            )
        if not ok:
            raise ExperimentError(
                f"The experiment run {execution.status}: {'; '.join(execution.problems)[:500]}"
            )
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            await store.set_run(s, ref.run_id, completed_through=CODING_STAGE)
        return {"execution_id": str(execution.id)}

    async def analyse_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        if deps.llm is None:
            raise LLMNotConfiguredError(
                "No model credentials are configured (GROQ_API_KEY or GEMINI_API_KEY)."
            )
        execution_id = uuid.UUID(str(state["execution_id"]))
        stage_id = await _begin(ref, RESULTS_STAGE, ANALYSIS_AGENT, "Analysing the results")

        async def on_repair(attempt: int, violations: list[Evaluation]) -> None:
            async with db.system_transaction(actor_type="agent", actor_id=ANALYSIS_AGENT) as s:
                await store.emit(
                    s,
                    ref,
                    agent=ANALYSIS_AGENT,
                    type="rules.repair",
                    stage=RESULTS_STAGE,
                    message=f"Symbolic checks failed ({', '.join(v.rule.id for v in violations)}); "
                    "repairing the analysis",
                    payload={"attempt": attempt, "violations": [v.to_dict() for v in violations]},
                )

        try:
            analysis = await run_analysis(
                db=db,
                llm=deps.llm,
                rules=deps.rules,
                ref=ref,
                stage_id=stage_id,
                execution_id=execution_id,
                on_repair=on_repair,
            )
        except Exception as exc:
            await _fail(ref, stage_id, RESULTS_STAGE, ANALYSIS_AGENT, exc)
            raise
        significant = sum(1 for c in analysis.statistics["comparisons"] if c.get("significant"))
        total = len(analysis.statistics["comparisons"])
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            failing = await store.failing_rules(s, analysis.id)
            await store.finish_stage(
                s, stage_id, StageStatus.succeeded, output_type="result_analysis", output_id=analysis.id
            )
            await store.emit(
                s,
                ref,
                agent=ANALYSIS_AGENT,
                type="analysis.created",
                stage=RESULTS_STAGE,
                message=f"Results analysis v{analysis.version}: {significant} of {total} comparison(s) "
                "significant"
                + (" · all checks passed" if not failing else f" · {', '.join(failing)} failing"),
                payload={
                    "analysis_id": str(analysis.id),
                    "version": analysis.version,
                    "failing_rules": failing,
                },
            )
            await store.set_run(s, ref.run_id, completed_through=RESULTS_STAGE)
        return {"analysis_id": str(analysis.id)}

    async def report_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        if deps.llm is None:
            raise LLMNotConfiguredError(
                "No model credentials are configured (GROQ_API_KEY or GEMINI_API_KEY)."
            )
        feedback = state.get("report_feedback")
        stage_id = await _begin(
            ref,
            REPORT_STAGE,
            REPORT_AGENT,
            "Revising the report with your feedback" if feedback else "Writing the research report",
        )

        async def on_repair(attempt: int, violations: list[Evaluation]) -> None:
            async with db.system_transaction(actor_type="agent", actor_id=REPORT_AGENT) as s:
                await store.emit(
                    s,
                    ref,
                    agent=REPORT_AGENT,
                    type="rules.repair",
                    stage=REPORT_STAGE,
                    message=f"Symbolic checks failed ({', '.join(v.rule.id for v in violations)}); "
                    "repairing the report",
                    payload={"attempt": attempt, "violations": [v.to_dict() for v in violations]},
                )

        previous = state.get("report_id")
        try:
            report = await run_report(
                db=db,
                llm=deps.llm,
                rules=deps.rules,
                ref=ref,
                stage_id=stage_id,
                analysis_id=uuid.UUID(str(state["analysis_id"])),
                feedback=feedback,
                previous_id=uuid.UUID(previous) if previous and feedback else None,
                on_repair=on_repair,
            )
        except Exception as exc:
            await _fail(ref, stage_id, REPORT_STAGE, REPORT_AGENT, exc)
            raise
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            await store.finish_stage(
                s, stage_id, StageStatus.waiting_approval, output_type="report", output_id=report.id
            )
            failing = await store.failing_rules(s, report.id)
            await store.emit(
                s,
                ref,
                agent=REPORT_AGENT,
                type="report.created",
                stage=REPORT_STAGE,
                message=f"Report v{report.version}: {len(report.references_list)} reference(s)"
                + (" · all checks passed" if not failing else f" · {', '.join(failing)} failing"),
                payload={"report_id": str(report.id), "version": report.version, "failing_rules": failing},
            )
        return {"report_id": str(report.id), "report_feedback": None, "decision": None}

    async def report_review_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        report_id = uuid.UUID(str(state["report_id"]))
        async with db.system_transaction() as s:
            report = await s.get(Report, report_id)
            assert report is not None
            failing = await store.failing_rules(s, report_id)
        decision = await _gate(
            ref,
            gate=ApprovalGate.report,
            stage=REPORT_STAGE,
            target_type="report",
            target_id=report_id,
            version=report.version,
            summary={
                "title": report.content.get("title"),
                "references": len(report.references_list),
                "failing_rules": failing,
            },
            waiting=f"Waiting for your final review of report v{report.version}",
        )
        await _decided(
            ref,
            REPORT_STAGE,
            report_id,
            Report,
            decision,
            {
                "approve": "You approved the final report",
                "reject": "You rejected the report",
                "request_revision": "You asked for a revised report",
            },
        )
        kind = decision["decision"]
        if kind == "approve":
            async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
                await s.execute(
                    update(Report)
                    .where(
                        Report.project_id == ref.project_id,
                        Report.status == "approved",
                        Report.id != report_id,
                    )
                    .values(status="superseded")
                )
                await store.set_run(
                    s,
                    ref.run_id,
                    status=RunStatus.completed,
                    completed_through=REPORT_STAGE,
                    finished_at=store.now(),
                )
                await store.set_project_workflow(s, ref.project_id, ProjectStatus.completed, REPORT_STAGE)
                await store.emit(
                    s,
                    ref,
                    agent=ENGINE,
                    type="run.completed",
                    stage=REPORT_STAGE,
                    message=f"Report v{report.version} approved. The research run is complete.",
                    payload={"report_id": str(report_id)},
                )
        return {
            "decision": decision,
            "report_feedback": decision.get("feedback") if kind == "request_revision" else None,
            "close_reason": "report" if kind == "reject" else None,
        }

    # ------------------------------------------------------------------ controller (Phase 9)

    async def controller_node(state: WorkflowState) -> dict[str, Any]:
        """Bias / quality / drift review of the literature and synthesis."""
        ref = _ref(state)
        plan, _question = await _context(ref, state)
        snap = await review_snapshot(
            db,
            ref.project_id,
            ref.run_id,
            uuid.UUID(str(state["synthesis_id"])) if state.get("synthesis_id") else None,
            plan,
        )
        decision = await controller.review(db, deps.rules, ref, SYN_STAGE, snap)
        can_change = int(state.get("plan_changes") or 0) < deps.max_plan_changes
        propose = decision.propose_plan_change and can_change
        async with db.system_transaction(actor_type="agent", actor_id=controller.AGENT) as s:
            await store.emit(
                s,
                ref,
                agent=controller.AGENT,
                type="controller.reviewed",
                stage=SYN_STAGE,
                message=f"Controller review of the literature: {decision.summary}"
                + (" · proposing a plan change for your approval" if propose else ""),
                payload={"findings": len(decision.findings), "propose_plan_change": propose},
            )
        return {
            "plan_change_reasons": decision.reasons if propose else None,
            "plan_change_findings": [str(f.id) for f in decision.findings if f.severity == "error"]
            if propose
            else None,
            "plan_change_feedback": None,
        }

    async def propose_plan_change_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        if deps.llm is None:
            raise LLMNotConfiguredError(
                "No model credentials are configured (GROQ_API_KEY or GEMINI_API_KEY)."
            )
        current = uuid.UUID(str(state["approved_plan_id"]))
        reasons = state.get("plan_change_reasons") or []
        human = state.get("plan_change_feedback")
        feedback = (
            "The research controller found problems with the literature review that this plan produced:\n"
            + "\n".join(f"- {r}" for r in reasons)
            + "\nRevise the plan (search queries, scope, sub-questions) to address them, "
            "keeping the research question."
            + (f"\nResearcher's feedback on the previous proposal: {human}" if human else "")
        )
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            project, question = await store.project_context(s, ref.project_id)
            previous = await s.get(ResearchPlan, current)
            assert previous is not None and question is not None
            stage_exec = await store.start_stage(s, ref, STAGE)
            await store.set_run(s, ref.run_id, status=RunStatus.running, current_stage=STAGE)
            await store.emit(
                s,
                ref,
                agent=controller.AGENT,
                type="stage.started",
                stage=STAGE,
                message="Drafting a plan change for the controller's findings",
                payload={"attempt": stage_exec.attempt, "reasons": reasons},
            )
            domain, context, question_text, stage_id = (
                project.domain,
                project.description,
                question.text,
                stage_exec.id,
            )
        try:
            result = await run_planning_agent(
                llm=deps.llm,
                rules=deps.rules,
                meter=store.make_meter(db, ref, stage_id, STAGE),
                question=question_text,
                context=context,
                domain=domain,
                revision_feedback=feedback,
                previous_plan=ResearchPlanDraft.model_validate(previous.content),
            )
        except Exception as exc:
            await _fail(ref, stage_id, STAGE, controller.AGENT, exc)
            raise
        async with db.system_transaction(actor_type="agent", actor_id=controller.AGENT) as s:
            plan = await store.save_plan(
                s,
                ref,
                content=result.plan.model_dump(mode="json"),
                rules_passed=result.passed,
                author_type="agent",
                author_id=controller.AGENT,
                based_on=current,
                revision_feedback=feedback,
            )
            await store.save_evaluations(
                s,
                ref,
                stage_execution_id=stage_id,
                target_type="research_plan",
                target_id=plan.id,
                evaluations=result.evaluations,
            )
            await store.finish_stage(
                s, stage_id, StageStatus.waiting_approval, output_type="research_plan", output_id=plan.id
            )
        return {"proposed_plan_id": str(plan.id), "decision": None}

    async def plan_change_review_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        plan_id = uuid.UUID(str(state["proposed_plan_id"]))
        async with db.system_transaction() as s:
            plan = await s.get(ResearchPlan, plan_id)
            assert plan is not None
            failing = await store.failing_rules(s, plan_id)
        decision = await _gate(
            ref,
            gate=ApprovalGate.plan_change,
            stage=STAGE,
            target_type="research_plan",
            target_id=plan_id,
            version=plan.version,
            summary={
                "reasons": state.get("plan_change_reasons") or [],
                "based_on": state.get("approved_plan_id"),
                "failing_rules": failing,
            },
            waiting=f"The controller proposes plan v{plan.version}; waiting for your approval",
        )
        finding_ids = [uuid.UUID(f) for f in state.get("plan_change_findings") or []]
        async with db.system_transaction() as s:
            approval = await s.scalar(
                select(ApprovalRow)
                .where(ApprovalRow.target_id == plan_id)
                .order_by(ApprovalRow.created_at.desc())
                .limit(1)
            )
        if approval is not None and finding_ids:
            await controller.link_approval(db, finding_ids, approval.id)
        kind = decision["decision"]
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            if kind == "approve":
                await s.execute(
                    update(ResearchPlan)
                    .where(
                        ResearchPlan.project_id == ref.project_id,
                        ResearchPlan.status.in_(["pending_approval", "approved"]),
                        ResearchPlan.id != plan_id,
                    )
                    .values(status="superseded")
                )
                await s.execute(
                    update(ResearchPlan).where(ResearchPlan.id == plan_id).values(status="approved")
                )
            else:
                status = "superseded" if kind == "request_revision" else "rejected"
                await s.execute(update(ResearchPlan).where(ResearchPlan.id == plan_id).values(status=status))
            await store.emit(
                s,
                ref,
                agent=ENGINE,
                type="approval.decided",
                stage=STAGE,
                message={
                    "approve": f"You approved plan change v{plan.version}; repeating the literature review",
                    "request_revision": "You asked the controller for a different plan change",
                    "reject": "You declined the plan change; continuing with the current plan",
                }[kind],
                payload={"decision": kind, "feedback": decision.get("feedback")},
            )
        if kind == "approve":
            await controller.set_status(db, finding_ids, "addressed")
            return {
                "decision": decision,
                "approved_plan_id": str(plan_id),
                "plan_changes": int(state.get("plan_changes") or 0) + 1,
            }
        return {
            "decision": decision,
            "plan_change_feedback": decision.get("feedback") if kind == "request_revision" else None,
        }

    async def close_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        reason = state.get("close_reason") or "plan"
        label = {
            "plan": "Plan",
            "gaps": "Gaps",
            "design": "Experiment design",
            "code": "Experiment code",
            "report": "Report",
        }[reason]
        stage = {
            "plan": STAGE,
            "gaps": GAP_STAGE,
            "design": DESIGN_STAGE,
            "code": CODING_STAGE,
            "report": REPORT_STAGE,
        }[reason]
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            run = await store.load_run(s, ref.run_id)
            await store.set_run(
                s,
                ref.run_id,
                status=RunStatus.cancelled,
                error=f"{label} rejected by researcher",
                finished_at=store.now(),
            )
            await store.set_project_workflow(
                s,
                ref.project_id,
                ProjectStatus.paused,
                run.completed_through if (reason != "plan" and run) else None,
            )
            await store.emit(
                s,
                ref,
                agent=ENGINE,
                type="run.closed",
                stage=stage,
                message=f"Run closed after the {label.lower()} was rejected. "
                "Earlier work is kept; start a new run when ready.",
            )
        return {}

    def route(state: WorkflowState) -> Literal["approve_plan", "plan", "close"]:
        kind = (state.get("decision") or {}).get("decision")
        return {"approve": "approve_plan", "request_revision": "plan", "reject": "close"}[str(kind)]  # type: ignore[return-value]

    def route_start(
        state: WorkflowState,
    ) -> Literal["plan", "literature", "gaps", "design", "coding", "analyse", "report"]:
        start = state.get("start_from")
        if start == "analysis":
            return "analyse"
        if start == "report":
            return "report"
        return start if start in ("literature", "gaps", "design", "coding") else "plan"  # type: ignore[return-value]

    def route_design(state: WorkflowState) -> Literal["coding", "design", "close"]:
        kind = (state.get("decision") or {}).get("decision")
        return {"approve": "coding", "request_revision": "design", "reject": "close"}[str(kind)]  # type: ignore[return-value]

    def route_code(state: WorkflowState) -> Literal["execute", "coding", "close"]:
        kind = (state.get("decision") or {}).get("decision")
        return {"approve": "execute", "request_revision": "coding", "reject": "close"}[str(kind)]  # type: ignore[return-value]

    def route_report(state: WorkflowState) -> Literal["report", "close", "__end__"]:
        kind = (state.get("decision") or {}).get("decision")
        return {"approve": END, "request_revision": "report", "reject": "close"}[str(kind)]  # type: ignore[return-value]

    def route_controller(state: WorkflowState) -> Literal["propose_plan_change", "gaps"]:
        return "propose_plan_change" if state.get("plan_change_reasons") else "gaps"

    def route_plan_change(state: WorkflowState) -> Literal["literature", "propose_plan_change", "gaps"]:
        kind = (state.get("decision") or {}).get("decision")
        return {"approve": "literature", "request_revision": "propose_plan_change", "reject": "gaps"}[
            str(kind)
        ]  # type: ignore[return-value]

    def route_gaps(state: WorkflowState) -> Literal["select_gap", "gaps", "close"]:
        kind = (state.get("decision") or {}).get("decision")
        return {"approve": "select_gap", "request_revision": "gaps", "reject": "close"}[str(kind)]  # type: ignore[return-value]

    g = StateGraph(WorkflowState)
    g.add_node("plan", plan_node)
    g.add_node("review", review_node)
    g.add_node("approve_plan", approve_plan_node)
    g.add_node("literature", literature_node)
    g.add_node("synthesis", synthesis_node)
    g.add_node("gaps", gaps_node)
    g.add_node("controller", controller_node)
    g.add_node("propose_plan_change", propose_plan_change_node)
    g.add_node("plan_change_review", plan_change_review_node)
    g.add_node("gap_review", gap_review_node)
    g.add_node("select_gap", select_gap_node)
    g.add_node("design", design_node)
    g.add_node("design_review", design_review_node)
    g.add_node("coding", coding_node)
    g.add_node("code_review", code_review_node)
    g.add_node("execute", execute_node)
    g.add_node("analyse", analyse_node)
    g.add_node("report", report_node)
    g.add_node("report_review", report_review_node)
    g.add_node("close", close_node)
    g.add_conditional_edges(
        START,
        route_start,
        {
            "plan": "plan",
            "literature": "literature",
            "gaps": "gaps",
            "design": "design",
            "coding": "coding",
            "analyse": "analyse",
            "report": "report",
        },
    )
    g.add_edge("plan", "review")
    g.add_conditional_edges(
        "review", route, {"approve_plan": "approve_plan", "plan": "plan", "close": "close"}
    )
    g.add_edge("approve_plan", "literature")
    g.add_edge("literature", "synthesis")
    g.add_edge("synthesis", "controller")
    g.add_conditional_edges(
        "controller", route_controller, {"propose_plan_change": "propose_plan_change", "gaps": "gaps"}
    )
    g.add_edge("propose_plan_change", "plan_change_review")
    g.add_conditional_edges(
        "plan_change_review",
        route_plan_change,
        {"literature": "literature", "propose_plan_change": "propose_plan_change", "gaps": "gaps"},
    )
    g.add_edge("gaps", "gap_review")
    g.add_conditional_edges(
        "gap_review", route_gaps, {"select_gap": "select_gap", "gaps": "gaps", "close": "close"}
    )
    g.add_edge("select_gap", "design")
    g.add_edge("design", "design_review")
    g.add_conditional_edges(
        "design_review", route_design, {"coding": "coding", "design": "design", "close": "close"}
    )
    g.add_edge("coding", "code_review")
    g.add_conditional_edges(
        "code_review", route_code, {"execute": "execute", "coding": "coding", "close": "close"}
    )
    g.add_edge("execute", "analyse")
    g.add_edge("analyse", "report")
    g.add_edge("report", "report_review")
    g.add_conditional_edges("report_review", route_report, {"report": "report", "close": "close", END: END})
    g.add_edge("close", END)
    return g
