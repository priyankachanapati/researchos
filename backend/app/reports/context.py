"""The facts a report is written from, gathered deterministically from approved artifacts.

Everything the Report agent may state comes from here: the question and plan, the verified
papers (keyed P1…Pn in review rank order), the synthesis claims with their papers, the selected gap
with its evidence, the approved design, the executed code's provenance, and the results analysis
(statistics and interpretation). The same context is stored with the report, so exports and the
number check can be reproduced exactly.
"""

import re
import uuid
from typing import Any

from sqlalchemy import func, select

from app.db.models import (
    Claim,
    ClaimEvidence,
    EvidenceItem,
    Execution,
    Experiment,
    ExperimentCode,
    GapEvidence,
    GapSet,
    LiteratureSearch,
    Paper,
    Project,
    ProjectPaper,
    ResearchGap,
    ResearchPlan,
    ResultAnalysis,
    Synthesis,
    WorkflowRun,
)
from app.db.session import Database

# Internal evidence labels ("E14", "(E21-E24)") from older stored texts are not citations.
_LABEL_GROUP = re.compile(r"\s*\((?:e\.g\.,?\s*)?E\d+(?:\s*[–‑-]\s*E?\d+)?(?:\s*,\s*E\d+)*\)")
_LABEL = re.compile(r"(?<![\w-])E\d+(?:\s*[–‑-]\s*E?\d+)?\b")


def strip_labels(text: str) -> str:
    text = _LABEL_GROUP.sub("", text or "")
    text = _LABEL.sub("the evidence", text)
    return re.sub(r"\s{2,}", " ", text).strip()


class ReportContextError(ValueError):
    """The artifacts a report needs are missing (permanent)."""


def _paper_json(key: str, p: Paper) -> dict[str, Any]:
    return {
        "key": key,
        "id": str(p.id),
        "title": p.title,
        "authors": p.authors,
        "year": p.year,
        "venue": p.venue,
        "doi": p.doi,
        "arxiv_id": p.arxiv_id,
        "url": p.url,
    }


async def build_context(db: Database, project_id: uuid.UUID, analysis_id: uuid.UUID) -> dict[str, Any]:
    async with db.system_transaction() as s:
        analysis = await s.get(ResultAnalysis, analysis_id)
        if analysis is None or analysis.project_id != project_id:
            raise ReportContextError("The results analysis to report on is missing.")
        execution = await s.get(Execution, analysis.execution_id)
        code = await s.get(ExperimentCode, execution.code_id) if execution else None
        exp = await s.get(Experiment, analysis.experiment_id)
        if execution is None or code is None or exp is None:
            raise ReportContextError("The experiment behind the analysis is missing.")
        project = await s.get(Project, project_id)
        run = await s.get(WorkflowRun, analysis.run_id) if analysis.run_id else None
        gap = await s.get(ResearchGap, exp.gap_id) if exp.gap_id else None
        gap_set = await s.get(GapSet, gap.gap_set_id) if gap else None
        synthesis = (
            await s.get(Synthesis, gap_set.synthesis_id)
            if gap_set and gap_set.synthesis_id
            else await s.scalar(
                select(Synthesis)
                .where(Synthesis.project_id == project_id)
                .order_by(Synthesis.version.desc())
                .limit(1)
            )
        )
        plan = await s.scalar(
            select(ResearchPlan)
            .where(ResearchPlan.project_id == project_id, ResearchPlan.status == "approved")
            .order_by(ResearchPlan.version.desc())
            .limit(1)
        )
        from app.db.repositories import latest_questions  # local import: avoids a cycle at startup

        question = (await latest_questions(s, [project_id])).get(project_id)

        rows = (
            await s.execute(
                select(Paper, ProjectPaper.rank)
                .join(ProjectPaper, ProjectPaper.paper_id == Paper.id)
                .where(
                    ProjectPaper.project_id == project_id,
                    ProjectPaper.included.is_(True),
                    Paper.metadata_verified.is_(True),
                )
                .order_by(ProjectPaper.rank)
            )
        ).all()
        papers = {f"P{i}": _paper_json(f"P{i}", p) for i, (p, _rank) in enumerate(rows, start=1)}
        key_of = {p["id"]: k for k, p in papers.items()}

        claims: list[dict[str, Any]] = []
        if synthesis is not None:
            claim_rows = (
                await s.execute(
                    select(Claim, EvidenceItem.paper_id, ClaimEvidence.stance)
                    .join(ClaimEvidence, ClaimEvidence.claim_id == Claim.id)
                    .join(EvidenceItem, EvidenceItem.id == ClaimEvidence.evidence_id)
                    .where(Claim.synthesis_id == synthesis.id, EvidenceItem.verified.is_(True))
                    .order_by(Claim.position)
                )
            ).all()
            by_claim: dict[uuid.UUID, dict[str, Any]] = {}
            for claim, paper_id, stance in claim_rows:
                entry = by_claim.setdefault(
                    claim.id,
                    {
                        "text": strip_labels(claim.text),
                        "type": claim.claim_type,
                        "supporting": [],
                        "contradicting": [],
                    },
                )
                key = key_of.get(str(paper_id))
                bucket = "contradicting" if stance == "contradicts" else "supporting"
                if key and key not in entry[bucket]:
                    entry[bucket].append(key)
            claims = [c for c in by_claim.values() if c["supporting"] or c["contradicting"]]

        gap_info: dict[str, Any] | None = None
        if gap is not None:
            ev = (
                await s.execute(
                    select(EvidenceItem.paper_id, EvidenceItem.quote, GapEvidence.role)
                    .join(GapEvidence, GapEvidence.evidence_id == EvidenceItem.id)
                    .where(GapEvidence.gap_id == gap.id, EvidenceItem.verified.is_(True))
                )
            ).all()
            gap_info = {
                "title": strip_labels(gap.title),
                "description": strip_labels(gap.description),
                "rationale": strip_labels(gap.rationale),
                "type": gap.gap_type,
                "type_reason": strip_labels(gap.type_reason),
                "evidence": [
                    {"paper": key_of[str(pid)], "role": role, "quote": quote[:300]}
                    for pid, quote, role in ev
                    if str(pid) in key_of
                ],
            }

        findings: dict[str, list[str]] = {}
        quote_rows = (
            await s.execute(
                select(EvidenceItem.paper_id, EvidenceItem.kind, EvidenceItem.quote)
                .where(
                    EvidenceItem.project_id == project_id,
                    EvidenceItem.verified.is_(True),
                    EvidenceItem.kind.in_(("finding_quote", "limitation_quote")),
                )
                .order_by(EvidenceItem.created_at)
            )
        ).all()
        for pid, kind, quote in quote_rows:
            key = key_of.get(str(pid))
            if key and len(findings.setdefault(key, [])) < 4:
                label = "limitation" if kind == "limitation_quote" else "finding"
                findings[key].append(f"{label}: {quote[:260]}")
        for key, quotes in findings.items():
            papers[key]["evidence"] = quotes

        searches = (
            await s.execute(
                select(LiteratureSearch.source, func.count())
                .where(LiteratureSearch.project_id == project_id, LiteratureSearch.status == "ok")
                .group_by(LiteratureSearch.source)
            )
        ).all()

    return {
        "project": {"title": project.title if project else ""},
        "question": question.text if question else "",
        "question_version": question.version if question else None,
        "objectives": [
            o.get("statement") or o.get("text") or ""
            for o in (plan.content.get("objectives", []) if plan else [])
        ],
        "papers": papers,
        "databases": sorted(src for src, _n in searches),
        "claims": claims,
        "gap": gap_info,
        "design": {k: v for k, v in exp.content.items() if k != "repairs"},
        "design_version": exp.version,
        "code": {
            "version": code.version,
            "entrypoint": code.entrypoint,
            "notes": code.notes,
            "documentation": [
                {k: c.get(k) for k in ("source", "section", "url", "used_for")}
                for c in code.kb_citations
                if c.get("verified")
            ],
        },
        "execution": {
            "id": str(execution.id),
            "provider": execution.provider,
            "duration_ms": execution.duration_ms,
            "timeout_s": execution.timeout_s,
            "notes": (execution.results or {}).get("notes", ""),
        },
        "analysis": {
            "id": str(analysis.id),
            "version": analysis.version,
            "statistics": analysis.statistics,
            "interpretation": {k: v for k, v in analysis.content.items() if k != "repairs"},
            "rules_passed": analysis.rules_passed,
        },
        "run_seed": run.seed if run else None,
    }
