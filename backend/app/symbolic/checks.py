"""Pure check functions referenced by the rule catalogue (app/symbolic/rules/*.toml).

Each takes (target, context, params) and returns a CheckResult with an explanation a
researcher can read and `details` listing exactly what failed.
"""

import re
from collections.abc import Mapping
from typing import Any

from app.symbolic.engine import CheckFn, CheckResult

_STOP = set(
    "a an and are as at be by can do does for from how i in into is it its of on or our the this to "
    "using use we what when which while with without vs versus than compared between".split()
)


def _terms(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9][a-z0-9+.\-]*", text.lower())
    return {w.rstrip(".") for w in words if w not in _STOP and len(w) > 2}


def objectives_covered_by_stages(plan: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    covered = {oid for st in plan.stages for oid in st.objective_ids}
    missing = [o.id for o in plan.objectives if o.id not in covered]
    if missing:
        return CheckResult(
            False, f"No stage works towards objective(s) {', '.join(missing)}.", {"uncovered": missing}
        )
    return CheckResult(True, f"All {len(plan.objectives)} objectives are served by at least one stage.")


def objective_references_valid(plan: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    ids = [o.id for o in plan.objectives]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    known = set(ids)
    dangling = sorted(
        {f"{st.stage}→{oid}" for st in plan.stages for oid in st.objective_ids if oid not in known}
        | {f"{q.id}→{oid}" for q in plan.sub_questions for oid in q.objective_ids if oid not in known}
    )
    unlinked_q = [q.id for q in plan.sub_questions if not q.objective_ids]
    if dupes or dangling or unlinked_q:
        parts = []
        if dupes:
            parts.append(f"duplicate objective ids {', '.join(dupes)}")
        if dangling:
            parts.append(f"references to unknown objectives ({', '.join(dangling)})")
        if unlinked_q:
            parts.append(f"sub-questions with no objective ({', '.join(unlinked_q)})")
        return CheckResult(
            False,
            "Invalid objective references: " + "; ".join(parts) + ".",
            {"duplicates": dupes, "dangling": dangling, "unlinked_sub_questions": unlinked_q},
        )
    return CheckResult(True, "Every stage and sub-question references existing objectives.")


def stages_match_research_type(plan: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    required = list(ctx["required_stages"])
    actual = [st.stage for st in plan.stages]
    if actual == required:
        return CheckResult(True, f"Stages match the {ctx['domain']} pipeline: {' → '.join(required)}.")
    missing = [s for s in required if s not in actual]
    extra = [s for s in actual if s not in required]
    dupes = sorted({s for s in actual if actual.count(s) > 1})
    problems = []
    if missing:
        problems.append(f"missing {', '.join(missing)}")
    if extra:
        problems.append(f"not allowed for this research type: {', '.join(extra)}")
    if dupes:
        problems.append(f"duplicated {', '.join(dupes)}")
    if not problems:
        problems.append("stages are out of order")
    return CheckResult(
        False,
        "Pipeline stages are wrong: " + "; ".join(problems) + f". Expected {' → '.join(required)}.",
        {"expected": required, "actual": actual, "missing": missing, "extra": extra, "duplicates": dupes},
    )


def search_queries_valid(plan: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    qs = [q.strip() for q in plan.search_queries]
    norm = [q.lower() for q in qs]
    dupes = sorted({q for q in norm if norm.count(q) > 1})
    bad_len = [q for q in qs if not 3 <= len(q) <= 200]
    if not 3 <= len(qs) <= 8 or dupes or bad_len:
        return CheckResult(
            False,
            f"{len(qs)} search queries (need 3–8 distinct queries of 3–200 characters)"
            + (f"; duplicates: {', '.join(dupes)}" if dupes else "")
            + (f"; bad length: {len(bad_len)}" if bad_len else "")
            + ".",
            {"count": len(qs), "duplicates": dupes, "bad_length": bad_len},
        )
    return CheckResult(True, f"{len(qs)} distinct search queries.")


def objectives_measurable(plan: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    n = len(plan.objectives)
    no_criteria = [o.id for o in plan.objectives if not [c for c in o.success_criteria if c.strip()]]
    if not 2 <= n <= 6 or no_criteria or not plan.sub_questions:
        reasons = []
        if not 2 <= n <= 6:
            reasons.append(f"{n} objectives (need 2–6)")
        if no_criteria:
            reasons.append(f"no success criteria for {', '.join(no_criteria)}")
        if not plan.sub_questions:
            reasons.append("no sub-questions")
        return CheckResult(
            False,
            "Objectives are not measurable: " + "; ".join(reasons) + ".",
            {"objective_count": n, "missing_criteria": no_criteria},
        )
    return CheckResult(
        True, f"{n} objectives, each with success criteria; {len(plan.sub_questions)} sub-questions."
    )


def question_preserved(plan: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    original = _terms(str(ctx["question"]))
    restated = _terms(plan.research_question)
    if not original:
        return CheckResult(True, "No key terms to compare.")
    overlap = len(original & restated) / len(original)
    lost = sorted(original - restated)
    ok = overlap >= float(params.get("min_overlap", 0.5))
    msg = f"{overlap:.0%} of the question's key terms are kept in the restated question"
    return CheckResult(
        ok,
        msg + ("." if ok else f"; missing: {', '.join(lost[:8])}."),
        {"overlap": round(overlap, 3), "missing_terms": lost},
    )


def resources_fit_research_type(plan: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    types = [r.type for r in plan.resources]
    if ctx["domain"] == "ai_ml":
        missing = [t for t in ("dataset", "library") if t not in types]
        if missing:
            return CheckResult(False, f"AI/ML plan names no {' or '.join(missing)}.", {"missing": missing})
        return CheckResult(True, "Datasets and libraries are named.")
    problems = []
    if "literature_source" not in types:
        problems.append("no literature source")
    if "compute" in types:
        problems.append("requests compute although no experiments run")
    if problems:
        return CheckResult(False, "Literature-only plan: " + "; ".join(problems) + ".", {"types": types})
    return CheckResult(True, "Literature sources named; no compute requested.")


def risks_and_outcomes_present(plan: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    outcomes = [o for o in plan.expected_outcomes if o.strip()]
    risks = [r for r in plan.risks if r.risk.strip() and r.mitigation.strip()]
    if not outcomes or not risks:
        return CheckResult(
            False,
            "Missing "
            + " and ".join(
                x for x, ok in (("expected outcomes", outcomes), ("risks with mitigations", risks)) if not ok
            )
            + ".",
        )
    return CheckResult(True, f"{len(outcomes)} expected outcomes, {len(risks)} risks with mitigations.")


def approval_target_compliant(target: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    failing = list(ctx.get("failing_rules", []))
    if ctx.get("decision") == "approve" and failing:
        return CheckResult(
            False,
            f"Cannot approve: the plan still fails {', '.join(failing)}. Request a revision instead.",
            {"failing_rules": failing},
        )
    return CheckResult(True, "Decision is allowed.")


# ----------------------------------------------------------------------------- literature review
# target: app.orchestration.literature_stage.ReviewSummary


def included_papers_verified(review: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    bad = [p for p in review.included if not p["verified"]]
    if bad:
        return CheckResult(
            False,
            f"{len(bad)} included paper(s) have unverified metadata.",
            {"unverified": [p["title"][:120] for p in bad]},
        )
    return CheckResult(
        True,
        f"All {len(review.included)} included papers resolve at Crossref or arXiv with a matching title.",
    )


def enough_papers_analysed(review: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    need = int(params.get("min_papers", 3))
    have = review.analysed
    if have < need:
        return CheckResult(
            False,
            f"Only {have} paper(s) could be analysed; at least {need} are needed for a synthesis. "
            "Broaden the search queries in the plan or add API keys for more sources.",
            {"analysed": have, "required": need},
        )
    return CheckResult(True, f"{have} papers analysed (minimum {need}).", {"analysed": have})


def quotes_verified(review: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    total, bad = review.quotes_total, review.quotes_unverified
    if total == 0:
        return CheckResult(False, "No quotes were extracted, so no evidence is available.", {"quotes": 0})
    if bad:
        return CheckResult(
            False,
            f"{bad} of {total} extracted quotes were not found verbatim in the papers; they are flagged "
            "and excluded from the evidence.",
            {"unverified": bad, "total": total},
        )
    return CheckResult(
        True, f"All {total} extracted quotes were found verbatim in the papers.", {"total": total}
    )


def multiple_databases(review: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    used = sorted(review.databases_with_results)
    if len(used) < 2:
        return CheckResult(
            False,
            f"Results came from {len(used)} database(s) ({', '.join(used) or 'none'}); "
            "a single source can bias "
            "the review.",
            {"databases": used},
        )
    return CheckResult(
        True, f"Results came from {len(used)} databases: {', '.join(used)}.", {"databases": used}
    )


def full_text_coverage(review: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    n = len(review.included)
    full = review.full_text
    if n and full * 2 < n:
        return CheckResult(
            False,
            f"Only {full} of {n} included papers had open-access full text; the rest were analysed from "
            "abstracts.",
            {"full_text": full, "included": n},
        )
    return CheckResult(
        True, f"{full} of {n} included papers were analysed from full text.", {"full_text": full}
    )


# ----------------------------------------------------------------------------- synthesis
# target: app.agents.synthesis.SynthesisDraft; ctx from synthesis.rule_context()


def claims_cite_evidence(draft: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    known = set(ctx["evidence_papers"])
    bad = [
        i
        for i, c in enumerate(draft.claims, start=1)
        if not c.evidence or any(e.id not in known for e in c.evidence)
    ]
    if bad:
        return CheckResult(
            False,
            f"Claim(s) {', '.join(map(str, bad))} cite no evidence or cite labels that do not exist.",
            {"claims": bad},
        )
    return CheckResult(True, f"All {len(draft.claims)} claims cite existing evidence.")


def consensus_needs_two_papers(draft: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    papers = ctx["evidence_papers"]
    bad = [
        i
        for i, c in enumerate(draft.claims, start=1)
        if c.claim_type == "consensus"
        and len({papers[e.id] for e in c.evidence if e.stance == "supports" and e.id in papers}) < 2
    ]
    if bad:
        return CheckResult(
            False,
            f"Consensus claim(s) {', '.join(map(str, bad))} are supported by fewer than "
            "two different papers.",
            {"claims": bad},
        )
    n = sum(c.claim_type == "consensus" for c in draft.claims)
    return CheckResult(True, f"All {n} consensus claims are supported by at least two papers.")


def contradiction_needs_both_sides(
    draft: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]
) -> CheckResult:
    from app.agents.synthesis import two_sided

    papers = ctx["evidence_papers"]
    bad = []
    for i, c in enumerate(draft.claims, start=1):
        if c.claim_type != "contradiction":
            continue
        sup = {papers[e.id] for e in c.evidence if e.stance == "supports" and e.id in papers}
        opp = {papers[e.id] for e in c.evidence if e.stance == "contradicts" and e.id in papers}
        if not two_sided(sup, opp):
            bad.append(i)
    if bad:
        return CheckResult(
            False,
            f"Contradiction claim(s) {', '.join(map(str, bad))} lack evidence on both sides "
            "from different papers.",
            {"claims": bad},
        )
    n = sum(c.claim_type == "contradiction" for c in draft.claims)
    return CheckResult(True, f"All {n} contradiction claims cite both sides from different papers.")


def sub_questions_addressed(draft: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    wanted = list(ctx.get("sub_question_ids", []))
    covered = {sid for c in draft.claims for sid in c.sub_question_ids}
    missing = [sid for sid in wanted if sid not in covered]
    if missing:
        return CheckResult(
            False, f"No claim addresses sub-question(s) {', '.join(missing)}.", {"unaddressed": missing}
        )
    return CheckResult(True, f"Every sub-question ({len(wanted)}) is addressed by at least one claim.")


def evidence_breadth(draft: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    papers = ctx["evidence_papers"]
    used = {papers[e.id] for c in draft.claims for e in c.evidence if e.id in papers}
    total = int(ctx.get("included_papers", 0))
    if total and len(used) * 2 < total:
        return CheckResult(
            False,
            f"Claims draw on {len(used)} of {total} included papers; most of the literature is unused.",
            {"used": len(used), "included": total},
        )
    return CheckResult(True, f"Claims draw on {len(used)} of {total} included papers.", {"used": len(used)})


# ----------------------------------------------------------------------------- research gaps
# gap_set target: app.agents.gaps.GapSetDraft; research_gap target: an object with
# gap_type, facts (from gaps.assign_type) and recency; see app/orchestration/gaps_stage.py


def gaps_cite_evidence(draft: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    known = set(ctx["known_labels"])
    bad = [
        i
        for i, g in enumerate(draft.gaps, start=1)
        if not g.supporting or any(x not in known for x in g.supporting + g.counter)
    ]
    if bad:
        return CheckResult(
            False,
            f"Gap(s) {', '.join(map(str, bad))} cite no supporting evidence or labels that do not exist.",
            {"gaps": bad},
        )
    return CheckResult(True, f"All {len(draft.gaps)} gaps cite existing evidence.")


def no_novelty_claims(draft: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    from app.agents.gaps import NOVELTY

    hits = []
    for i, g in enumerate(draft.gaps, start=1):
        for text in (g.title, g.description, g.rationale):
            m = NOVELTY.search(text)
            if m:
                hits.append({"gap": i, "phrase": m.group(0)})
                break
    if hits:
        phrases = ", ".join(f'gap {h["gap"]}: "{h["phrase"]}"' for h in hits)
        return CheckResult(
            False,
            f"Novelty is claimed ({phrases}); describe what the evidence lacks instead.",
            {"hits": hits},
        )
    return CheckResult(True, "No gap claims novelty.")


def enough_gap_choices(draft: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    need = int(params.get("min_gaps", 2))
    n = len(draft.gaps)
    if n < need:
        return CheckResult(
            False, f"Only {n} gap(s) proposed; the researcher should have at least {need} to choose from."
        )
    return CheckResult(True, f"{n} gaps to choose from.")


def author_reported_has_quote(gap: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if gap.gap_type != "author_reported":
        return CheckResult(True, "Not labelled author-reported.")
    quotes = gap.facts.get("author_stated_quotes") or []
    if not quotes:
        return CheckResult(
            False, "Labelled author-reported without a verified quote in which the authors state it."
        )
    return CheckResult(
        True, f"Backed by verified author statement(s) {', '.join(quotes)}.", {"quotes": quotes}
    )


def candidate_requirements(gap: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if gap.gap_type not in ("candidate", "no_prior_work_found"):
        return CheckResult(True, "Not labelled as a candidate gap.")
    f = gap.facts
    need = int(params.get("min_papers", 2))
    problems = []
    if f.get("supporting_papers", 0) < need:
        problems.append(f"supported by {f.get('supporting_papers', 0)} paper(s), needs {need}")
    if not f.get("search_sources_ok"):
        problems.append("no targeted search succeeded")
    if f.get("addressing_results", 0):
        problems.append(f"{f['addressing_results']} search result(s) address it")
    if problems:
        return CheckResult(False, "Candidate requirements not met: " + "; ".join(problems) + ".", dict(f))
    return CheckResult(
        True,
        f"Recurs across {f['supporting_papers']} papers; the targeted search found no work addressing it.",
        dict(f),
    )


def no_prior_work_requirements(gap: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if gap.gap_type != "no_prior_work_found":
        return CheckResult(True, "Not labelled no-prior-work-found.")
    f = gap.facts
    need = int(params.get("min_sources", 2))
    sources = f.get("search_sources_ok") or []
    if (
        len(sources) < need
        or not f.get("searched_at")
        or f.get("addressing_results", 0)
        or f.get("partial_results", 0)
    ):
        return CheckResult(
            False,
            f"The logged search does not support this label (sources: {', '.join(sources) or 'none'}).",
            dict(f),
        )
    return CheckResult(
        True,
        f"Search-bounded: {len(sources)} databases ({', '.join(sources)}) searched on "
        f"{f['searched_at']} with no "
        "addressing work. Not a claim of novelty.",
        dict(f),
    )


def gap_evidence_recent(gap: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    years = int(params.get("years", 3))
    latest = gap.recency.get("latest_supporting_year")
    current = int(ctx.get("current_year", 0))
    if latest is None:
        return CheckResult(False, "No publication year is known for the supporting papers.")
    if current and latest < current - years:
        return CheckResult(
            False,
            f"The newest supporting paper is from {latest}; the gap may have been addressed since "
            f"(checked {current}).",
            {"latest": latest},
        )
    return CheckResult(True, f"Newest supporting paper: {latest}.", {"latest": latest})


def gap_selection_valid(target: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if ctx.get("gate") != "gap" or ctx.get("decision") != "approve":
        return CheckResult(True, "Not a gap selection.")
    selected = ctx.get("selected_gap_id")
    if not selected:
        return CheckResult(False, "Select one gap to continue.")
    if selected not in set(ctx.get("gap_ids") or []):
        return CheckResult(False, "The selected gap does not belong to this gap set.")
    return CheckResult(True, "A gap from this set was selected.")


CHECKS: dict[str, CheckFn] = {
    "objectives_covered_by_stages": objectives_covered_by_stages,
    "objective_references_valid": objective_references_valid,
    "stages_match_research_type": stages_match_research_type,
    "search_queries_valid": search_queries_valid,
    "objectives_measurable": objectives_measurable,
    "question_preserved": question_preserved,
    "resources_fit_research_type": resources_fit_research_type,
    "risks_and_outcomes_present": risks_and_outcomes_present,
    "approval_target_compliant": approval_target_compliant,
    "included_papers_verified": included_papers_verified,
    "enough_papers_analysed": enough_papers_analysed,
    "quotes_verified": quotes_verified,
    "multiple_databases": multiple_databases,
    "full_text_coverage": full_text_coverage,
    "claims_cite_evidence": claims_cite_evidence,
    "consensus_needs_two_papers": consensus_needs_two_papers,
    "contradiction_needs_both_sides": contradiction_needs_both_sides,
    "sub_questions_addressed": sub_questions_addressed,
    "evidence_breadth": evidence_breadth,
    "gaps_cite_evidence": gaps_cite_evidence,
    "no_novelty_claims": no_novelty_claims,
    "enough_gap_choices": enough_gap_choices,
    "author_reported_has_quote": author_reported_has_quote,
    "candidate_requirements": candidate_requirements,
    "no_prior_work_requirements": no_prior_work_requirements,
    "gap_evidence_recent": gap_evidence_recent,
    "gap_selection_valid": gap_selection_valid,
}
