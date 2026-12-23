"""What the Adaptive Research Controller looks at after the literature review and synthesis.

A deterministic snapshot of the run's review, built from Postgres only: the included papers
(venue, authors, year, databases that returned them, full-text status), the review searches,
the verified evidence by kind, and the synthesis claims with the sub-questions they address.
The CTL-* rules (`app/symbolic/rules/controller.toml`) evaluate it.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.agents.planning import ResearchPlanDraft
from app.db.models import (
    Claim,
    ClaimEvidence,
    EvidenceItem,
    LiteratureSearch,
    Paper,
    ProjectPaper,
    Synthesis,
)
from app.db.session import Database

PREPRINT_VENUES = ("arxiv", "biorxiv", "medrxiv", "ssrn", "preprint", "research square")


@dataclass
class ReviewSnapshot:
    papers: list[dict[str, Any]] = field(default_factory=list)  # included papers
    searches: list[dict[str, Any]] = field(default_factory=list)  # review searches of this run
    evidence_kinds: dict[str, int] = field(default_factory=dict)  # verified evidence by kind
    claims: list[dict[str, Any]] = field(default_factory=list)  # {type, papers, sub_questions}
    sub_questions: dict[str, str] = field(default_factory=dict)  # id → question
    year_now: int = field(default_factory=lambda: datetime.now(UTC).year)

    def to_dict(self) -> dict[str, Any]:
        return {
            "papers": len(self.papers),
            "searches": len(self.searches),
            "evidence_kinds": self.evidence_kinds,
            "claims": len(self.claims),
            "sub_questions": list(self.sub_questions),
        }


def is_preprint(venue: str | None) -> bool:
    v = (venue or "").lower()
    return any(p in v for p in PREPRINT_VENUES)


async def review_snapshot(
    db: Database,
    project_id: uuid.UUID,
    run_id: uuid.UUID,
    synthesis_id: uuid.UUID | None,
    plan: ResearchPlanDraft,
) -> ReviewSnapshot:
    snap = ReviewSnapshot(sub_questions={q.id: q.question for q in plan.sub_questions})
    async with db.system_transaction() as s:
        rows = (
            await s.execute(
                select(Paper, ProjectPaper.found_by)
                .join(ProjectPaper, ProjectPaper.paper_id == Paper.id)
                .where(ProjectPaper.project_id == project_id, ProjectPaper.included.is_(True))
            )
        ).all()
        snap.papers = [
            {
                "id": str(p.id),
                "title": p.title,
                "venue": p.venue,
                "year": p.year,
                "authors": [str(a.get("name") or "") if isinstance(a, dict) else str(a) for a in p.authors],
                "databases": sorted(
                    {f.get("source") for f in found if f.get("source")} | set(p.sources or [])
                ),
                "fulltext": p.fulltext_status,
            }
            for p, found in rows
        ]
        snap.searches = [
            {"source": src, "status": st, "results": n}
            for src, st, n in (
                await s.execute(
                    select(
                        LiteratureSearch.source, LiteratureSearch.status, LiteratureSearch.result_count
                    ).where(LiteratureSearch.run_id == run_id, LiteratureSearch.purpose == "review")
                )
            ).all()
        ]
        for kind, verified in (
            await s.execute(
                select(EvidenceItem.kind, EvidenceItem.verified).where(EvidenceItem.project_id == project_id)
            )
        ).all():
            if verified:
                snap.evidence_kinds[kind] = snap.evidence_kinds.get(kind, 0) + 1
        if synthesis_id is None:
            synthesis_id = await s.scalar(
                select(Synthesis.id)
                .where(Synthesis.project_id == project_id)
                .order_by(Synthesis.version.desc())
                .limit(1)
            )
        if synthesis_id is not None:
            claim_rows = (
                await s.execute(
                    select(Claim.id, Claim.claim_type, Claim.sub_question_ids, EvidenceItem.paper_id)
                    .join(ClaimEvidence, ClaimEvidence.claim_id == Claim.id)
                    .join(EvidenceItem, EvidenceItem.id == ClaimEvidence.evidence_id)
                    .where(Claim.synthesis_id == synthesis_id)
                )
            ).all()
            by_claim: dict[Any, dict[str, Any]] = {}
            for cid, ctype, sqs, pid in claim_rows:
                c = by_claim.setdefault(
                    cid, {"type": ctype, "papers": set(), "sub_questions": list(sqs or [])}
                )
                c["papers"].add(str(pid))
            snap.claims = [{**c, "papers": sorted(c["papers"])} for c in by_claim.values()]
    return snap
