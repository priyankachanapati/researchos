"""Evaluation of a project for the report (approved architecture §18, Phase 10).

Three measures, each computed from the stored research record (nothing is sampled or estimated
here except the energy figures, which keep their CodeCarbon label):

- **Traceability:** the share of outputs that carry provenance: included papers with verified
  metadata, quotes found verbatim, claims and gaps linked to verified evidence, code citations
  verified against the documentation, numbers in the analysis and report traced to the data,
  report citations resolved to papers, cited sentences judged supported, and gates decided
  explicitly at an approval (not auto-approved or cancelled). Traceability measures mechanical
  provenance only; it cannot see an invented claim that carries no number or citation.
- **Repeatability:** (a) the statistics recomputed from the stored results.json equal the stored
  statistics; (b) the report renders to identical bytes twice; (c) the approved code re-run in a fresh
  sandbox with the same seeds and data (`kind = repeat`) reproduces the metrics; (d) every run records
  its seed, models and rule versions.
- **Efficiency:** tokens, model calls, waiting time and estimated local energy per stage and per
  output (per included paper, per report), and the share of tokens spent on rule repairs.
"""

import hashlib
import json
import math
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.analysis import analysis_texts as _analysis_texts
from app.agents.report import ReportDraft, report_texts
from app.analysis.numbers import _NUMBER
from app.analysis.statistics import compute_statistics
from app.db.models import (
    Approval,
    Claim,
    ClaimEvidence,
    EvidenceItem,
    Execution,
    Experiment,
    ExperimentCode,
    GapEvidence,
    GapSet,
    LLMCall,
    Paper,
    Project,
    ProjectPaper,
    Report,
    ResearchGap,
    ResultAnalysis,
    RuleEvaluationRow,
    Synthesis,
    WorkflowRun,
)
from app.energy.summary import project_summary
from app.reports.references import CITATION, cited_keys


def _ratio(num: int, den: int) -> dict[str, Any] | None:
    return {"numerator": num, "denominator": den, "value": num / den} if den else None


def _numbers_in(texts: list[str]) -> int:
    return sum(len(list(_NUMBER.finditer(CITATION.sub("", t or "")))) for t in texts)


def _unmatched(evaluation: RuleEvaluationRow | None) -> int:
    if evaluation is None:
        return 0
    return len((evaluation.details or {}).get("unmatched", []))


async def _rule(s: AsyncSession, target_id: uuid.UUID, rule_id: str) -> RuleEvaluationRow | None:
    row: RuleEvaluationRow | None = await s.scalar(
        select(RuleEvaluationRow)
        .where(RuleEvaluationRow.target_id == target_id, RuleEvaluationRow.rule_id == rule_id)
        .order_by(RuleEvaluationRow.created_at.desc())
        .limit(1)
    )
    return row


def _close(a: Any, b: Any, tol: float = 1e-9) -> bool:
    """Deep equality with a float tolerance (JSON round-trips can change the last bits)."""
    if isinstance(a, float) or isinstance(b, float):
        try:
            return math.isclose(float(a), float(b), rel_tol=tol, abs_tol=tol)
        except (TypeError, ValueError):
            return False
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_close(a[k], b[k], tol) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_close(x, y, tol) for x, y in zip(a, b, strict=True))
    return bool(a == b)


def compare_results(original: dict[str, Any], repeat: dict[str, Any]) -> dict[str, Any]:
    """Metric-by-metric comparison of two results.json files (same conditions and seeds).

    Reported per metric, because some metrics are deterministic (accuracy, coverage) and others are
    measurements of the machine (latency), which are not expected to repeat exactly.
    """

    def index(r: dict[str, Any]) -> dict[tuple[str, int, str], float]:
        return {
            (e["name"], int(e["seed"]), m): float(v)
            for e in r.get("conditions", [])
            for m, v in (e.get("metrics") or {}).items()
        }

    a, b = index(original), index(repeat)
    common = sorted(set(a) & set(b))
    per_metric: dict[str, dict[str, Any]] = {}
    for key in common:
        m = per_metric.setdefault(
            key[2], {"values": 0, "identical": 0, "max_abs_difference": 0.0, "max_rel_difference": 0.0}
        )
        d = abs(a[key] - b[key])
        m["values"] += 1
        m["identical"] += int(d == 0)
        m["max_abs_difference"] = max(m["max_abs_difference"], d)
        if a[key]:
            m["max_rel_difference"] = max(m["max_rel_difference"], d / abs(a[key]))
    for m in per_metric.values():
        m["reproduced_exactly"] = m["identical"] == m["values"]
    return {
        "values_compared": len(common),
        "missing_in_repeat": len(set(a) - set(b)),
        "identical": sum(m["identical"] for m in per_metric.values()),
        "per_metric": per_metric,
        "reproduced": bool(common)
        and not (set(a) ^ set(b))
        and all(m["reproduced_exactly"] for m in per_metric.values()),
    }


async def traceability(s: AsyncSession, project_id: uuid.UUID) -> dict[str, Any]:
    out: dict[str, Any] = {}
    papers = (
        (
            await s.execute(
                select(Paper.metadata_verified)
                .join(ProjectPaper, ProjectPaper.paper_id == Paper.id)
                .where(ProjectPaper.project_id == project_id, ProjectPaper.included.is_(True))
            )
        )
        .scalars()
        .all()
    )
    out["papers_with_verified_metadata"] = _ratio(sum(1 for v in papers if v), len(papers))
    quotes = (
        await s.scalars(
            select(EvidenceItem.verified).where(
                EvidenceItem.project_id == project_id,
                EvidenceItem.kind.in_(("finding_quote", "limitation_quote")),
            )
        )
    ).all()
    out["quotes_found_verbatim"] = _ratio(sum(1 for v in quotes if v), len(quotes))

    synthesis = await s.scalar(
        select(Synthesis)
        .where(Synthesis.project_id == project_id)
        .order_by(Synthesis.version.desc())
        .limit(1)
    )
    if synthesis is not None:
        claim_ids = (await s.scalars(select(Claim.id).where(Claim.synthesis_id == synthesis.id))).all()
        linked = set(
            (
                await s.scalars(
                    select(ClaimEvidence.claim_id)
                    .join(EvidenceItem, EvidenceItem.id == ClaimEvidence.evidence_id)
                    .where(ClaimEvidence.claim_id.in_(claim_ids), EvidenceItem.verified.is_(True))
                )
            ).all()
        )
        out["claims_linked_to_verified_evidence"] = _ratio(len(linked), len(claim_ids))

    gap_set = await s.scalar(
        select(GapSet).where(GapSet.project_id == project_id).order_by(GapSet.version.desc()).limit(1)
    )
    if gap_set is not None:
        gap_ids = (await s.scalars(select(ResearchGap.id).where(ResearchGap.gap_set_id == gap_set.id))).all()
        grounded = set(
            (
                await s.scalars(
                    select(GapEvidence.gap_id)
                    .join(EvidenceItem, EvidenceItem.id == GapEvidence.evidence_id)
                    .where(GapEvidence.gap_id.in_(gap_ids), EvidenceItem.verified.is_(True))
                )
            ).all()
        )
        out["gaps_linked_to_verified_evidence"] = _ratio(len(grounded), len(gap_ids))

    code = await s.scalar(
        select(ExperimentCode)
        .where(ExperimentCode.project_id == project_id, ExperimentCode.status == "approved")
        .order_by(ExperimentCode.created_at.desc())
        .limit(1)
    )
    if code is not None:
        cites = code.kb_citations or []
        out["code_citations_verified"] = _ratio(sum(1 for c in cites if c.get("verified")), len(cites))

    analysis = await s.scalar(
        select(ResultAnalysis)
        .where(ResultAnalysis.project_id == project_id)
        .order_by(ResultAnalysis.version.desc())
        .limit(1)
    )
    if analysis is not None:
        from app.agents.analysis import ResultsAnalysisDraft

        draft = ResultsAnalysisDraft.model_validate(
            {k: v for k, v in analysis.content.items() if k != "repairs"}
        )
        total = _numbers_in(list(_analysis_texts(draft).values()))
        bad = _unmatched(await _rule(s, analysis.id, "RES-001"))
        out["analysis_numbers_traced"] = _ratio(total - bad, total)

    report = await s.scalar(
        select(Report)
        .where(Report.project_id == project_id)
        .order_by((Report.status == "approved").desc(), Report.version.desc())
        .limit(1)
    )
    if report is not None:
        draft_r = ReportDraft.model_validate(
            {k: v for k, v in report.content.items() if k in ReportDraft.model_fields}
        )
        texts = list(report_texts(draft_r).values())
        total = _numbers_in(texts)
        bad = _unmatched(await _rule(s, report.id, "REP-002"))
        out["report_numbers_traced"] = _ratio(total - bad, total)
        keys = cited_keys(texts)
        known = {r["key"] for r in report.references_list}
        out["report_citations_resolved"] = _ratio(sum(1 for k in keys if k in known), len(keys))
        rep8 = await _rule(s, report.id, "REP-008")
        judged = (rep8.details or {}).get("attributions") if rep8 else None
        if judged:
            ok = sum(1 for a in judged if a["verdict"] in ("supported", "partially"))
            out["cited_sentences_supported"] = _ratio(ok, len(judged))
        out["report_version"] = report.version
        out["report_status"] = report.status

    decisions = (
        await s.scalars(
            select(Approval.status).where(Approval.project_id == project_id, Approval.status != "pending")
        )
    ).all()
    human = [d for d in decisions if str(getattr(d, "value", d)) != "cancelled"]
    out["gates_decided_explicitly"] = _ratio(len(human), len(decisions))
    ratios = [v["value"] for v in out.values() if isinstance(v, dict) and "value" in v]
    out["overall"] = sum(ratios) / len(ratios) if ratios else None
    return out


async def repeatability(s: AsyncSession, project_id: uuid.UUID) -> dict[str, Any]:
    out: dict[str, Any] = {}
    analysis = await s.scalar(
        select(ResultAnalysis)
        .where(ResultAnalysis.project_id == project_id)
        .order_by(ResultAnalysis.version.desc())
        .limit(1)
    )
    if analysis is not None:
        execution = await s.get(Execution, analysis.execution_id)
        exp = await s.get(Experiment, analysis.experiment_id)
        if execution is not None and exp is not None and execution.results:
            again = compute_statistics(exp.content, execution.results)
            stored = {k: v for k, v in analysis.statistics.items() if k != "hypothesis_comparisons"}
            out["statistics_recomputed_identical"] = _close(stored, json.loads(json.dumps(again)))

    report = await s.scalar(
        select(Report).where(Report.project_id == project_id).order_by(Report.version.desc()).limit(1)
    )
    if report is not None:
        from app.reports.document import build_blocks, render_html

        project = await s.get(Project, project_id)
        data = {
            "content": report.content,
            "references_list": report.references_list,
            "context": report.context,
            "version": report.version,
            "status": report.status,
            "created_at": report.created_at,
            "model": report.model,
            "project_title": project.title if project else "",
        }
        h1 = hashlib.sha256(render_html(build_blocks(data, with_figures=False)).encode()).hexdigest()
        h2 = hashlib.sha256(render_html(build_blocks(data, with_figures=False)).encode()).hexdigest()
        out["report_render_identical"] = h1 == h2

    repeats = (
        await s.scalars(
            select(Execution)
            .where(Execution.project_id == project_id, Execution.kind == "repeat")
            .order_by(Execution.created_at.desc())
        )
    ).all()
    comparisons = []
    for r in repeats:
        original = await s.get(Execution, r.repeats_execution_id) if r.repeats_execution_id else None
        if original is not None and original.results and r.results:
            comparisons.append(
                {
                    "execution_id": str(r.id),
                    "status": r.status,
                    **compare_results(original.results, r.results),
                }
            )
        else:
            comparisons.append({"execution_id": str(r.id), "status": r.status, "reproduced": False})
    out["experiment_reruns"] = comparisons

    runs = (await s.scalars(select(WorkflowRun).where(WorkflowRun.project_id == project_id))).all()
    recorded = [
        r
        for r in runs
        if r.seed is not None and (r.config or {}).get("agent_model") and (r.config or {}).get("rules")
    ]
    out["runs_with_seed_model_and_rule_versions"] = _ratio(len(recorded), len(runs))
    return out


async def efficiency(s: AsyncSession, project_id: uuid.UUID, token_budget: int | None) -> dict[str, Any]:
    summary = await project_summary(s, project_id, token_budget)
    calls = (await s.scalars(select(LLMCall).where(LLMCall.project_id == project_id))).all()
    repair = sum(
        (c.input_tokens or 0) + (c.output_tokens or 0) for c in calls if c.purpose.startswith("repair")
    )
    total = summary["totals"]["input_tokens"] + summary["totals"]["output_tokens"]
    papers = (
        await s.scalars(
            select(ProjectPaper.paper_id).where(
                ProjectPaper.project_id == project_id, ProjectPaper.included.is_(True)
            )
        )
    ).all()
    lit = next((st for st in summary["stages"] if st["stage"] == "literature"), None)
    rep = next((st for st in summary["stages"] if st["stage"] == "report"), None)
    reports = (await s.scalars(select(Report.id).where(Report.project_id == project_id))).all()
    return {
        "tokens_total": total,
        "model_calls": summary["totals"]["calls"],
        "failed_calls": summary["totals"]["errors"],
        "repair_token_share": repair / total if total else None,
        "literature_tokens_per_included_paper": (lit["tokens"] / len(papers)) if lit and papers else None,
        "report_tokens_per_report_version": (rep["tokens"] / len(reports)) if rep and reports else None,
        "local_energy_kwh_estimated": summary["totals"]["local_energy_kwh"],
        "local_emissions_kg_estimated": summary["totals"]["local_emissions_kg"],
        "stages": [
            {k: st[k] for k in ("stage", "tokens", "token_share", "calls", "latency_ms", "local_energy_kwh")}
            for st in summary["stages"]
        ],
        "methods": summary["methods"],
    }


async def evaluate_project(
    s: AsyncSession, project_id: uuid.UUID, token_budget: int | None
) -> dict[str, Any]:
    return {
        "traceability": await traceability(s, project_id),
        "repeatability": await repeatability(s, project_id),
        "efficiency": await efficiency(s, project_id, token_budget),
    }
