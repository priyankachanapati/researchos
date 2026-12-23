"""Adaptive Research Controller: turns rule evaluations into findings and decides the next step.

After the literature review and synthesis the controller evaluates CTL-* rules on a deterministic
snapshot (`app.controller.snapshot`). Every failed rule becomes a `controller_findings` row with its
kind (bias, quality, drift), severity, evidence and recommendation. An error-severity finding whose
rule sets `propose_plan_change` makes the controller propose a revised plan, which a human must
approve at the ◆ plan-change gate before anything is redone. Failures are recorded the same way
when a run gives up (`record_failure`), with the stage to resume from.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from app.db.models import ControllerFinding, ResearchStage
from app.db.session import Database
from app.orchestration import store
from app.orchestration.store import RunRef
from app.symbolic.engine import Evaluation, RuleEngine

AGENT = "research-controller"


@dataclass
class ControllerDecision:
    findings: list[ControllerFinding]
    propose_plan_change: bool
    reasons: list[str]  # recommendations that motivate a plan change

    @property
    def summary(self) -> str:
        if not self.findings:
            return "No bias, quality or drift problems found"
        kinds: dict[str, int] = {}
        for f in self.findings:
            kinds[f.kind] = kinds.get(f.kind, 0) + 1
        return ", ".join(f"{n} {k}" for k, n in sorted(kinds.items()))


def _finding(ref: RunRef, stage: ResearchStage, e: Evaluation) -> ControllerFinding:
    params = dict(e.rule.params)
    return ControllerFinding(
        project_id=ref.project_id,
        owner_id=ref.owner_id,
        run_id=ref.run_id,
        stage=stage,
        kind=str(params.get("kind", "quality")),
        severity=e.rule.severity,
        code=e.rule.id,
        title=e.rule.title,
        description=e.explanation,
        evidence=dict(e.details),
        recommendation=str(params.get("recommendation", "")),
    )


async def review(
    db: Database,
    rules: RuleEngine,
    ref: RunRef,
    stage: ResearchStage,
    target: Any,
    context: dict[str, Any] | None = None,
) -> ControllerDecision:
    evaluations = rules.evaluate("controller_review", target, context or {})
    failed = [e for e in evaluations if not e.passed]
    findings = [_finding(ref, stage, e) for e in failed]
    propose = [e for e in failed if e.rule.severity == "error" and e.rule.params.get("propose_plan_change")]
    async with db.system_transaction(actor_type="agent", actor_id=AGENT) as s:
        for f in findings:
            s.add(f)
        await s.flush()
        await store.save_evaluations(
            s,
            ref,
            stage_execution_id=None,
            target_type="controller_review",
            target_id=ref.run_id,
            evaluations=evaluations,
        )
        for f in findings:
            await store.emit(
                s,
                ref,
                agent=AGENT,
                type="controller.finding",
                stage=stage,
                message=f"{f.kind.capitalize()} ({f.code}): {f.description}",
                payload={"finding_id": str(f.id), "severity": f.severity, "kind": f.kind},
            )
    return ControllerDecision(
        findings=findings,
        propose_plan_change=bool(propose),
        reasons=[
            f"{e.rule.id} {e.rule.title}: {e.explanation} {e.rule.params.get('recommendation', '')}"
            for e in propose
        ],
    )


async def link_approval(db: Database, finding_ids: list[uuid.UUID], approval_id: uuid.UUID) -> None:
    from sqlalchemy import update

    async with db.system_transaction(actor_type="agent", actor_id=AGENT) as s:
        await s.execute(
            update(ControllerFinding)
            .where(ControllerFinding.id.in_(finding_ids))
            .values(approval_id=approval_id)
        )


async def set_status(db: Database, finding_ids: list[uuid.UUID], status: str) -> None:
    from sqlalchemy import update

    async with db.system_transaction(actor_type="agent", actor_id=AGENT) as s:
        await s.execute(
            update(ControllerFinding).where(ControllerFinding.id.in_(finding_ids)).values(status=status)
        )


async def record_failure(
    db: Database, ref: RunRef, stage: ResearchStage | None, error: str, resume_from: str | None, attempts: int
) -> None:
    """A run that gave up after its retries: a failure finding with where to resume."""
    async with db.system_transaction(actor_type="agent", actor_id=AGENT) as s:
        f = ControllerFinding(
            project_id=ref.project_id,
            owner_id=ref.owner_id,
            run_id=ref.run_id,
            stage=stage,
            kind="failure",
            severity="error",
            code="CTL-FAIL-001",
            title="Stage failed after retries",
            description=error[:1000],
            evidence={"attempts": attempts, "resume_from": resume_from},
            recommendation=(
                "Fix the cause, then continue: the next run resumes from the last approved work "
                f"({resume_from})."
                if resume_from
                else "Fix the cause, then start a new run."
            ),
        )
        s.add(f)
        await s.flush()
        await store.emit(
            s,
            ref,
            agent=AGENT,
            type="controller.finding",
            stage=stage,
            message=f"Failure (CTL-FAIL-001): {error[:200]}",
            payload={
                "finding_id": str(f.id),
                "severity": "error",
                "kind": "failure",
                "resume_from": resume_from,
            },
        )
