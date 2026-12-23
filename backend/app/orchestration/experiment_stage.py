"""Experiment design, coding and sandboxed execution stages (Phase 6).

Design: selected gap + its verified evidence → Design agent → DES-* rules (repair) → versioned
experiment awaiting ◆ design approval.

Coding: approved design + dataset schemas + KB passages → Coding agent → KB citations checked →
static analysis (CODE-001…008) → smoke run in the sandbox (CODE-009: exits cleanly and
results.json matches the design). Failures are fed back for up to `max_attempts` drafts. The
final draft is stored with its checks, attempts and smoke execution and offered at the ◆ code
gate; code that never passed cannot be approved (CODEGATE-001).

Execution: the approved code runs once in a fresh sandbox (network off) within the design's
time budget; results.json is validated against the design and stored. Generated code never
runs on the platform's own servers.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from app.agents import coding as coding_agent
from app.agents import design as design_agent
from app.agents.planning import ResearchPlanDraft
from app.db.models import (
    EvidenceItem,
    Execution,
    Experiment,
    ExperimentCode,
    GapEvidence,
    Paper,
    ResearchGap,
    ResearchStage,
)
from app.db.session import Database
from app.experiments import datasets as ds
from app.experiments.contract import validate_results
from app.experiments.static_checks import analyse
from app.llm.client import StructuredLLM
from app.orchestration import store
from app.orchestration.literature_stage import answered_by, capturing, paper_ref
from app.orchestration.store import RunRef
from app.rag.models import Embedder
from app.rag.retrieval import retrieve
from app.sandbox.runner import ExecutionRequest, ExecutionResult, SandboxRunner, parse_json
from app.symbolic.engine import Evaluation, RuleEngine

DESIGN = ResearchStage.experiment_design
CODING = ResearchStage.coding


class ExperimentError(ValueError):
    """Permanent failure of the experiment stage (the run stops with this message)."""


class SandboxUnavailableError(RuntimeError):
    """The sandbox could not be reached; the job is retried later."""


@dataclass
class ExperimentToolkit:
    runner: SandboxRunner | None
    embedder_factory: Callable[[], Embedder]
    dataset_cache: Path
    max_minutes: int = 10
    smoke_timeout_s: int = 180
    max_attempts: int = 3
    require_code_approval: bool = True
    _embedder: Embedder | None = field(default=None, repr=False)

    def embedder(self) -> Embedder:
        if self._embedder is None:
            self._embedder = self.embedder_factory()
        return self._embedder


def build_experiment_toolkit(settings: Any, embedder_factory: Callable[[], Embedder]) -> ExperimentToolkit:
    from app.sandbox.runner import E2BRunner

    runner = (
        E2BRunner(api_key=settings.e2b_api_key.get_secret_value(), template=settings.sandbox_template)
        if settings.e2b_api_key
        else None
    )
    return ExperimentToolkit(
        runner=runner,
        embedder_factory=embedder_factory,
        dataset_cache=Path(settings.kb_cache_dir).parent / "datasets",
        max_minutes=settings.sandbox_max_minutes,
        smoke_timeout_s=settings.sandbox_smoke_timeout_s,
        max_attempts=settings.max_code_attempts,
        require_code_approval=settings.require_code_approval,
    )


Emit = Callable[[str, str, dict[str, Any] | None], Awaitable[None]]


# ============================================================================ design


async def gap_context(db: Database, gap_id: uuid.UUID) -> tuple[dict[str, Any], list[str]]:
    async with db.system_transaction() as s:
        gap = await s.get(ResearchGap, gap_id)
        if gap is None:
            raise ExperimentError("The selected gap no longer exists.")
        rows = (
            await s.execute(
                select(EvidenceItem, Paper.authors, Paper.year, GapEvidence.role)
                .join(GapEvidence, GapEvidence.evidence_id == EvidenceItem.id)
                .join(Paper, Paper.id == EvidenceItem.paper_id)
                .where(GapEvidence.gap_id == gap_id)
            )
        ).all()
    info = {
        "title": gap.title,
        "description": gap.description,
        "rationale": gap.rationale,
        "gap_type": gap.gap_type,
    }
    evidence = [f'[{role}] {paper_ref(a, y)}: "{ev.quote[:400]}"' for ev, a, y, role in rows]
    return info, evidence


async def run_design(
    *,
    db: Database,
    llm: StructuredLLM,
    rules: RuleEngine,
    toolkit: ExperimentToolkit,
    ref: RunRef,
    stage_id: uuid.UUID,
    plan: ResearchPlanDraft,
    question: str,
    gap_id: uuid.UUID,
    feedback: str | None = None,
    previous_id: uuid.UUID | None = None,
    on_repair: Callable[[int, list[Evaluation]], Awaitable[None]] | None = None,
) -> Experiment:
    gap, evidence = await gap_context(db, gap_id)
    previous = None
    if previous_id is not None:
        async with db.system_transaction() as s:
            prev = await s.get(Experiment, previous_id)
        previous = design_agent.ExperimentDesign.model_validate(prev.content) if prev else None
    meter, used = capturing(store.make_meter(db, ref, stage_id, DESIGN))
    result = await design_agent.run_design_agent(
        llm=llm,
        rules=rules,
        meter=meter,
        question=question,
        sub_questions=[q.question for q in plan.sub_questions],
        gap=gap,
        evidence=evidence,
        max_minutes=toolkit.max_minutes,
        feedback=feedback,
        previous=previous,
        on_repair=on_repair,
    )
    async with db.system_transaction(actor_type="agent", actor_id=design_agent.AGENT) as s:
        version = (
            int(
                await s.scalar(
                    select(func.coalesce(func.max(Experiment.version), 0)).where(
                        Experiment.project_id == ref.project_id
                    )
                )
                or 0
            )
            + 1
        )
        exp = Experiment(
            project_id=ref.project_id,
            owner_id=ref.owner_id,
            run_id=ref.run_id,
            gap_id=gap_id,
            version=version,
            content={**result.design.model_dump(mode="json"), "repairs": result.repairs},
            rules_passed=result.passed,
            revision_feedback=feedback,
            model=answered_by(used, llm.model),
        )
        s.add(exp)
        await s.flush()
        await store.save_evaluations(
            s,
            ref,
            stage_execution_id=stage_id,
            target_type="experiment",
            target_id=exp.id,
            evaluations=result.evaluations,
        )
    return exp


# ============================================================================ coding


async def kb_passages(
    db: Database, embedder: Embedder, design: dict[str, Any]
) -> list[coding_agent.KBPassage]:
    queries = [
        f"{design.get('title', '')}. {design.get('objective', '')}"[:400],
        " ".join(design.get("methodology", []))[:400],
        "; ".join(f"{m.get('name')}: {m.get('definition')}" for m in design.get("metrics", []))[:400],
    ]
    seen: set[int] = set()
    passages: list[coding_agent.KBPassage] = []
    async with db.system_transaction() as s:
        for q in [x for x in queries if x.strip()]:
            res = await retrieve(s, query=q, embedder=embedder, reranker=None, top_k=4)
            for p in res.passages:
                if p.chunk_id in seen:
                    continue
                seen.add(p.chunk_id)
                passages.append(
                    coding_agent.KBPassage(
                        f"K{len(passages) + 1}",
                        f"{p.source_name} {p.version}",
                        p.url,
                        p.heading_path,
                        p.content,
                    )
                )
    return passages[:10]


async def _record_execution(
    db: Database,
    ref: RunRef,
    code_id: uuid.UUID,
    kind: str,
    attempt: int,
    timeout_s: int,
    result: ExecutionResult,
    status: str,
    results: Any,
    problems: list[str],
) -> Execution:
    async with db.system_transaction(actor_type="agent", actor_id="sandbox") as s:
        row = Execution(
            code_id=code_id,
            project_id=ref.project_id,
            owner_id=ref.owner_id,
            run_id=ref.run_id,
            kind=kind,
            attempt=attempt,
            status=status,
            exit_code=result.exit_code,
            stdout_tail=result.stdout,
            stderr_tail=result.stderr,
            results=results if status == "succeeded" else None,
            problems=problems,
            sandbox_id=result.sandbox_id,
            provider=result.provider,
            duration_ms=result.duration_ms,
            timeout_s=timeout_s,
            cpu_seconds=result.cpu_seconds,
            peak_mem_mb=result.peak_mem_mb,
        )
        s.add(row)
        await s.flush()
        return row


def classify(result: ExecutionResult, design: dict[str, Any]) -> tuple[str, Any, list[str]]:
    """(status, parsed results, problems) for one sandbox run."""
    if result.error:
        raise SandboxUnavailableError(f"Sandbox unavailable: {result.error}")
    if result.timed_out:
        return "timeout", None, [f"the run exceeded its time limit ({result.stderr})"]
    if result.exit_code not in (0, None):
        lines = [x for x in result.stderr.strip().splitlines() if x.strip()]
        return "failed", None, [f"exit code {result.exit_code}: " + ("\n".join(lines[-15:]) or "no stderr")]
    parsed, err = parse_json(result.results_text)
    if err:
        return "invalid_results", None, [err]
    problems = validate_results(parsed, design)
    return ("succeeded", parsed, []) if not problems else ("invalid_results", None, problems)


def combined_feedback(current: str | None, earlier: list[tuple[int, str]]) -> str | None:
    """The researcher's feedback for this draft plus every earlier code-gate request for the same
    design, so a fix asked for once is not dropped when code is written again from the design."""
    lines = [
        f"- (on code v{v - 1}) {text.strip()}"
        for v, text in earlier
        if text and text.strip() != (current or "").strip()
    ]
    if not lines:
        return current
    carried = "Earlier requests for this design's code, which still apply:\n" + "\n".join(lines)
    return f"{current}\n\n{carried}" if current else carried


async def run_coding(
    *,
    db: Database,
    llm: StructuredLLM,
    rules: RuleEngine,
    toolkit: ExperimentToolkit,
    ref: RunRef,
    stage_id: uuid.UUID,
    experiment_id: uuid.UUID,
    emit: Emit,
    feedback: str | None = None,
    previous_code_id: uuid.UUID | None = None,
) -> ExperimentCode:
    if toolkit.runner is None:
        raise ExperimentError("The code sandbox is not configured on this server (set E2B_API_KEY).")
    async with db.system_transaction() as s:
        exp = await s.get(Experiment, experiment_id)
        prev_row = await s.get(ExperimentCode, previous_code_id) if previous_code_id else None
        earlier = (
            await s.execute(
                select(ExperimentCode.version, ExperimentCode.revision_feedback)
                .where(
                    ExperimentCode.experiment_id == experiment_id,
                    ExperimentCode.revision_feedback.is_not(None),
                )
                .order_by(ExperimentCode.version)
            )
        ).all()
    if exp is None:
        raise ExperimentError("The approved experiment design is missing.")
    design = exp.content
    prompt_feedback = combined_feedback(feedback, [(v, f) for v, f in earlier if f])
    dataset_ids = [d.get("dataset_id", "") for d in design.get("datasets", [])]
    embedder = toolkit.embedder()
    passages = await kb_passages(db, embedder, design)
    data = await ds.files_for(dataset_ids, db, embedder, toolkit.dataset_cache)
    schemas = ds.schema_text(dataset_ids)
    meter, used = capturing(store.make_meter(db, ref, stage_id, CODING))

    previous: coding_agent.CodeDraft | None = None
    if prev_row is not None:
        previous = coding_agent.CodeDraft(
            files=[coding_agent.SourceFile(**f) for f in prev_row.files],
            entrypoint=prev_row.entrypoint,
            notes=prev_row.notes,
            kb_citations=[],
        )
    problems: list[str] | None = None
    attempts: list[dict[str, Any]] = []
    draft: coding_agent.CodeDraft | None = None
    citations: list[dict[str, Any]] = []
    static_evals: list[Evaluation] = []
    exec_evals: list[Evaluation] = []
    smoke: tuple[ExecutionResult, str, Any, list[str]] | None = None
    ready = False
    for attempt in range(1, toolkit.max_attempts + 1):
        draft = await coding_agent.write_code(
            llm=llm,
            meter=meter,
            design=design,
            dataset_schemas=schemas,
            passages=passages,
            previous=previous,
            problems=problems,
            feedback=prompt_feedback if attempt == 1 else None,
        )
        citations = coding_agent.check_citations(draft, passages)
        files = {f.path: f.content for f in draft.files}
        report = analyse(files, draft.entrypoint)
        ctx = {"kb_verified": sum(c["verified"] for c in citations), "kb_total": len(citations)}
        static_evals = rules.evaluate("experiment_code", report, ctx)
        blocking = [e for e in static_evals if e.blocking]
        smoke = None
        exec_evals = []
        if blocking:
            problems = [f"{e.rule.id} {e.rule.title}: {e.explanation}" for e in blocking]
        else:
            result = await toolkit.runner.run(
                ExecutionRequest(
                    files=files,
                    data=data,
                    entrypoint=draft.entrypoint,
                    timeout_s=toolkit.smoke_timeout_s,
                    smoke=True,
                )
            )
            status, parsed, run_problems = classify(result, design)
            smoke = (result, status, parsed, run_problems)
            exec_evals = rules.evaluate("code_execution", None, {"status": status, "problems": run_problems})
            problems = None if status == "succeeded" else [f"Smoke run {status}: {p}" for p in run_problems]
        attempts.append(
            {"attempt": attempt, "problems": problems or [], "smoke": smoke[1] if smoke else "not run"}
        )
        await emit(
            "coding.attempt",
            f"Attempt {attempt}/{toolkit.max_attempts}: "
            + (
                "static checks and smoke run passed"
                if problems is None
                else f"{len(problems)} problem(s), " + (problems[0][:140] if problems else "")
            ),
            {"attempt": attempt, "problems": (problems or [])[:5]},
        )
        if problems is None:
            ready = True
            break
        previous = draft
    assert draft is not None

    async with db.system_transaction(actor_type="agent", actor_id=coding_agent.AGENT) as s:
        version = (
            int(
                await s.scalar(
                    select(func.coalesce(func.max(ExperimentCode.version), 0)).where(
                        ExperimentCode.experiment_id == experiment_id
                    )
                )
                or 0
            )
            + 1
        )
        code = ExperimentCode(
            experiment_id=experiment_id,
            project_id=ref.project_id,
            owner_id=ref.owner_id,
            run_id=ref.run_id,
            version=version,
            files=[f.model_dump() for f in draft.files],
            entrypoint=draft.entrypoint,
            notes=draft.notes,
            kb_citations=citations,
            static_checks=[e.to_dict() for e in static_evals + exec_evals],
            attempts=attempts,
            ready=ready,
            revision_feedback=feedback,
            model=answered_by(used, llm.model),
        )
        s.add(code)
        await s.flush()
        await store.save_evaluations(
            s,
            ref,
            stage_execution_id=stage_id,
            target_type="experiment_code",
            target_id=code.id,
            evaluations=static_evals + exec_evals,
        )
        code_id = code.id
    if smoke is not None:
        result, status, parsed, run_problems = smoke
        await _record_execution(
            db,
            ref,
            code_id,
            "smoke",
            len(attempts),
            toolkit.smoke_timeout_s,
            result,
            status,
            parsed,
            run_problems,
        )
    return code


# ============================================================================ execution


async def run_execution(
    *, db: Database, toolkit: ExperimentToolkit, ref: RunRef, code_id: uuid.UUID
) -> Execution:
    if toolkit.runner is None:
        raise ExperimentError("The code sandbox is not configured on this server (set E2B_API_KEY).")
    async with db.system_transaction() as s:
        code = await s.get(ExperimentCode, code_id)
        exp = await s.get(Experiment, code.experiment_id) if code else None
    if code is None or exp is None:
        raise ExperimentError("The approved code is missing.")
    design = exp.content
    dataset_ids = [d.get("dataset_id", "") for d in design.get("datasets", [])]
    data = await ds.files_for(dataset_ids, db, toolkit.embedder(), toolkit.dataset_cache)
    budget = int((design.get("budget") or {}).get("max_minutes", toolkit.max_minutes))
    timeout_s = max(60, min(budget, toolkit.max_minutes) * 60)
    files = {f["path"]: f["content"] for f in code.files}
    result = await toolkit.runner.run(
        ExecutionRequest(files=files, data=data, entrypoint=code.entrypoint, timeout_s=timeout_s, smoke=False)
    )
    status, parsed, problems = classify(result, design)
    return await _record_execution(db, ref, code_id, "full", 1, timeout_s, result, status, parsed, problems)
