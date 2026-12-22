"""The research workflow as a LangGraph state machine (Phase 3: planning stage).

    START → plan → review ──approved──▶ finalize → END
                     │ └──rejected──▶ close → END
                     └──revision requested──▶ plan (with the researcher's feedback)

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
from sqlalchemy import select, update

from app.agents.planning import AGENT as PLANNING_AGENT
from app.agents.planning import ResearchPlanDraft, run_planning_agent
from app.db.models import (
    ApprovalGate,
    ApprovalStatus,
    ProjectStatus,
    ResearchPlan,
    ResearchStage,
    RunStatus,
    StageExecution,
    StageStatus,
)
from app.db.session import Database
from app.llm.client import LLMNotConfiguredError, StructuredLLM
from app.orchestration import store
from app.orchestration.store import RunRef
from app.symbolic.engine import Evaluation, RuleEngine

ENGINE = "workflow-engine"
STAGE = ResearchStage.planning


class WorkflowState(TypedDict, total=False):
    run_id: str
    project_id: str
    owner_id: str
    plan_id: str | None
    revision_feedback: str | None
    decision: dict[str, Any] | None


@dataclass
class Deps:
    db: Database
    llm: StructuredLLM | None
    rules: RuleEngine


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
                await store.finish_stage(s, stage_id, StageStatus.failed, error=str(exc)[:1000])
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

    async def finalize_node(state: WorkflowState) -> dict[str, Any]:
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
            await store.set_run(
                s, ref.run_id, status=RunStatus.completed, completed_through=STAGE, finished_at=store.now()
            )
            await store.set_project_workflow(s, ref.project_id, ProjectStatus.paused, STAGE)
            await store.emit(
                s,
                ref,
                agent=ENGINE,
                type="run.completed",
                stage=STAGE,
                message="Planning complete. The approved plan is ready; "
                "literature analysis arrives in the next phase.",
                payload={"approved_plan_id": str(approved_id)},
            )
        return {}

    async def close_node(state: WorkflowState) -> dict[str, Any]:
        ref = _ref(state)
        async with db.system_transaction(actor_type="agent", actor_id=ENGINE) as s:
            await store.set_run(
                s,
                ref.run_id,
                status=RunStatus.cancelled,
                error="Plan rejected by researcher",
                finished_at=store.now(),
            )
            await store.set_project_workflow(s, ref.project_id, ProjectStatus.paused, None)
            await store.emit(
                s,
                ref,
                agent=ENGINE,
                type="run.closed",
                stage=STAGE,
                message="Run closed after the plan was rejected. Start a new run when ready.",
            )
        return {}

    def route(state: WorkflowState) -> Literal["finalize", "plan", "close"]:
        kind = (state.get("decision") or {}).get("decision")
        return {"approve": "finalize", "request_revision": "plan", "reject": "close"}[str(kind)]  # type: ignore[return-value]

    g = StateGraph(WorkflowState)
    g.add_node("plan", plan_node)
    g.add_node("review", review_node)
    g.add_node("finalize", finalize_node)
    g.add_node("close", close_node)
    g.add_edge(START, "plan")
    g.add_edge("plan", "review")
    g.add_conditional_edges("review", route, {"finalize": "finalize", "plan": "plan", "close": "close"})
    g.add_edge("finalize", END)
    g.add_edge("close", END)
    return g
