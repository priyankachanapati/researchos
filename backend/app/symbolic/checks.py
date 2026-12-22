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
}
