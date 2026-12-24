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
            f"Cannot approve: the {ctx.get('gate', 'plan')} still fails {', '.join(failing)}. "
            "Request a revision instead.",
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


# ----------------------------------------------------------------------------- experiment design
# target: app.agents.design.ExperimentDesign; ctx: {"max_minutes"}

_NOT_OFFLINE = re.compile(
    r"\b(llm|gpt|claude|gemini|groq|openai|chatbot|judge model|llm[- ]as[- ]a[- ]judge"
    r"|human (annotat|rat|judg|evaluat)"
    r"|crowd|api call|internet|download)",
    re.I,
)


def design_has_control_and_baseline(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    problems = []
    if not d.control.name:
        problems.append("no control condition")
    if not d.treatments:
        problems.append("no treatment condition")
    if not d.baselines:
        problems.append("no baseline named")
    names = [d.control.name] + [t.name for t in d.treatments]
    if len(set(names)) != len(names):
        problems.append("condition names are not unique")
    if any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_\-]{0,40}", n) for n in names):
        problems.append("condition names must be short identifiers (letters, digits, _ or -)")
    if problems:
        return CheckResult(False, "Design structure: " + "; ".join(problems) + ".", {"problems": problems})
    return CheckResult(
        True, f"Control {d.control.name!r} vs {len(d.treatments)} treatment(s); baselines named."
    )


def design_metrics_offline(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    names = {m.name for m in d.metrics}
    problems = [
        f"{dv.name} → undefined metric {dv.metric!r}"
        for dv in d.dependent_variables
        if dv.metric not in names
    ]
    online = [m.name for m in d.metrics if _NOT_OFFLINE.search(m.definition)]
    if not d.metrics:
        problems.append("no metric defined")
    if online:
        problems.append(f"metric(s) {', '.join(online)} need an LLM, a human or the network")
    if problems:
        return CheckResult(False, "Metrics: " + "; ".join(problems) + ".", {"problems": problems})
    return CheckResult(True, f"{len(d.metrics)} metric(s), all defined and computable from the data alone.")


def design_hypotheses_reference_variables(
    d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]
) -> CheckResult:
    ivs = {v.name for v in d.independent_variables}
    dvs = {v.name for v in d.dependent_variables}
    bad = [h.id for h in d.hypotheses if h.independent_variable not in ivs or h.dependent_variable not in dvs]
    if not d.hypotheses:
        return CheckResult(False, "No hypothesis is stated.")
    if bad:
        return CheckResult(
            False, f"Hypothesis(es) {', '.join(bad)} use variables that are not defined.", {"hypotheses": bad}
        )
    return CheckResult(True, f"All {len(d.hypotheses)} hypotheses use defined variables.")


def design_datasets_available(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    from app.experiments.datasets import CATALOGUE

    unknown = [x.dataset_id for x in d.datasets if x.dataset_id not in CATALOGUE]
    if not d.datasets:
        return CheckResult(False, "No dataset is named.")
    if unknown:
        return CheckResult(
            False,
            f"Dataset(s) {', '.join(unknown)} are not available offline; use the catalogue "
            f"({', '.join(CATALOGUE)}).",
            {"unknown": unknown},
        )
    return CheckResult(
        True, f"Datasets available and licensed: {', '.join(x.dataset_id for x in d.datasets)}."
    )


def design_budget_fits(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    limit = int(ctx.get("max_minutes", 10))
    problems = []
    if d.budget.max_minutes > limit or d.budget.max_minutes < 1:
        problems.append(f"time budget {d.budget.max_minutes} min outside 1–{limit} min")
    if not d.budget.seeds:
        problems.append("no seeds")
    if problems:
        return CheckResult(False, "Budget: " + "; ".join(problems) + ".", {"problems": problems})
    return CheckResult(True, f"{d.budget.max_minutes} min within the {limit}-min sandbox limit.")


def design_enough_seeds(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    need = int(params.get("min_seeds", 3))
    n = len(set(d.budget.seeds))
    if n < need:
        return CheckResult(False, f"{n} seed(s); at least {need} make variance visible.")
    return CheckResult(True, f"{n} seeds.")


def design_names_test(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if len(d.statistical_test.strip()) < 5:
        return CheckResult(False, "No statistical test is named.")
    return CheckResult(True, f"Statistical test: {d.statistical_test[:120]}")


# ----------------------------------------------------------------------------- experiment code
# target: app.experiments.static_checks.StaticReport; ctx: {"kb_verified": int}


def code_parses(r: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if not r.entrypoint_present:
        return CheckResult(False, "The entrypoint file is missing.")
    if r.syntax_errors:
        return CheckResult(
            False, "Syntax errors: " + "; ".join(r.syntax_errors[:5]), {"errors": r.syntax_errors}
        )
    return CheckResult(True, "All files parse and the entrypoint exists.")


def code_no_forbidden(r: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if r.forbidden:
        return CheckResult(False, "Forbidden: " + "; ".join(r.forbidden[:6]), {"findings": r.forbidden})
    return CheckResult(True, "No networking, process, dynamic-code or destructive operations.")


def code_known_packages(r: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if r.unknown_imports:
        return CheckResult(
            False,
            "Packages not installed in the sandbox: " + "; ".join(r.unknown_imports[:6]),
            {"imports": r.unknown_imports},
        )
    return CheckResult(True, "Only the standard library and the preinstalled scientific stack are imported.")


def code_paths_contained(r: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if r.absolute_paths:
        return CheckResult(
            False, "Absolute paths outside the working directory: " + "; ".join(r.absolute_paths[:5])
        )
    return CheckResult(True, "File access stays in the working directory.")


def code_sets_seeds(r: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if not r.seeds_set:
        return CheckResult(False, "No random seed is set (random.seed, numpy seeding or random_state).")
    return CheckResult(True, "Random seeds are set.")


def code_writes_results(r: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if not r.writes_results:
        return CheckResult(False, "The code never writes results.json.")
    return CheckResult(True, "Writes results.json.")


def code_supports_smoke(r: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if not r.reads_smoke:
        return CheckResult(False, "The code does not read SMOKE, so the smoke test runs the full experiment.")
    return CheckResult(True, "Supports the quick SMOKE mode.")


def code_kb_grounded(r: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    verified = int(ctx.get("kb_verified", 0))
    total = int(ctx.get("kb_total", 0))
    if verified == 0:
        return CheckResult(False, f"No verified documentation citation ({total} given).", {"total": total})
    return CheckResult(
        True, f"{verified} of {total} documentation citations verified.", {"verified": verified}
    )


def smoke_run_succeeded(target: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    status = ctx.get("status")
    problems = list(ctx.get("problems") or [])
    if status != "succeeded":
        return CheckResult(
            False, f"Smoke run {status}: " + ("; ".join(problems[:4]) or "see stderr"), {"problems": problems}
        )
    return CheckResult(True, "The smoke run finished and results.json matches the design.")


def code_ready_for_approval(target: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if ctx.get("gate") != "code" or ctx.get("decision") != "approve":
        return CheckResult(True, "Not a code approval.")
    if not ctx.get("code_ready"):
        return CheckResult(
            False, "This code has not passed its static checks and smoke run; request a revision instead."
        )
    return CheckResult(True, "Code passed static checks and the smoke run.")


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
    "design_has_control_and_baseline": design_has_control_and_baseline,
    "design_metrics_offline": design_metrics_offline,
    "design_hypotheses_reference_variables": design_hypotheses_reference_variables,
    "design_datasets_available": design_datasets_available,
    "design_budget_fits": design_budget_fits,
    "design_enough_seeds": design_enough_seeds,
    "design_names_test": design_names_test,
    "code_parses": code_parses,
    "code_no_forbidden": code_no_forbidden,
    "code_known_packages": code_known_packages,
    "code_paths_contained": code_paths_contained,
    "code_sets_seeds": code_sets_seeds,
    "code_writes_results": code_writes_results,
    "code_supports_smoke": code_supports_smoke,
    "code_kb_grounded": code_kb_grounded,
    "smoke_run_succeeded": smoke_run_succeeded,
    "code_ready_for_approval": code_ready_for_approval,
}


# ============================================================================ results analysis (Phase 7)

_NEGATED_SIGNIFICANCE = re.compile(
    r"\b(?:not|no|non|nor|never|without|lack(?:s|ed)?|fail(?:s|ed)? to (?:reach|achieve)|did not reach|"
    r"insignificant)\b[^.;]{0,40}?signific|non-?significan|insignifican",
    re.IGNORECASE,
)
_SIGNIFICANCE = re.compile(
    r"\bsignificant(?:ly)?\b|\b(?:reach|achiev|attain)\w*\s+(?:statistical\s+)?significance",
    re.IGNORECASE,
)


def _metric_terms(metric: str) -> set[str]:
    words = {w for w in re.split(r"[^a-z]+", metric.lower()) if len(w) >= 4}
    return {metric.lower(), metric.replace("_", " ").lower(), *words}


def _sentences(text: str) -> list[str]:
    # Full sentences only: a clause after ";" keeps the subject named earlier in the sentence.
    return [s for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()]


def _sentence_case(text: str) -> str:
    return text[:1].upper() + text[1:]


def _positive_significance(sentence: str) -> bool:
    if not _SIGNIFICANCE.search(sentence):
        return False
    stripped = _NEGATED_SIGNIFICANCE.sub("", sentence)
    return bool(_SIGNIFICANCE.search(stripped))


def analysis_numbers_match(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    from app.agents.analysis import analysis_texts
    from app.analysis.numbers import unmatched_numbers

    pct = ctx.get("percent_numbers")
    bad = unmatched_numbers(
        analysis_texts(d),
        set(ctx.get("allowed_numbers") or ()),
        ctx.get("p_values") or [],
        set(pct) if pct is not None else None,
        adjusted_p_values=[c.get("p_adjusted") for c in (ctx.get("comparisons") or {}).values()],
    )
    if bad:
        listing = "; ".join(f"{m.text!r} in {m.field}" for m in bad[:8])
        return CheckResult(
            False,
            f"{len(bad)} number(s) match nothing in results.json, the statistics or the design: {listing}.",
            {"unmatched": [{"text": m.text, "field": m.field} for m in bad]},
        )
    return CheckResult(True, "Every number traces to results.json, the statistics or the design.")


def analysis_verdicts_consistent(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    comparisons: Mapping[str, Mapping[str, Any]] = ctx.get("comparisons") or {}
    mapping: Mapping[str, list[str]] = ctx.get("mapping") or {}
    problems: list[str] = []
    for f in d.findings:
        comp = comparisons.get(f.comparison_id)
        if comp is None:
            problems.append(f"{f.hypothesis_id}: comparison {f.comparison_id!r} does not exist")
            continue
        if f.comparison_id not in mapping.get(f.hypothesis_id, []):
            problems.append(f"{f.hypothesis_id}: {f.comparison_id} does not test this hypothesis")
            continue
        observed = {"higher": "increase", "lower": "decrease"}.get(comp.get("direction", ""), "none")
        matches = observed != "none" and f.expected_direction in (observed, "change")
        if comp.get("significant"):
            if matches and f.verdict != "supported":
                problems.append(
                    f"{f.hypothesis_id}: the difference is significant in the predicted direction, so the "
                    f"verdict must be 'supported', not '{f.verdict}'"
                )
            if not matches and f.verdict != "not_supported":
                problems.append(
                    f"{f.hypothesis_id}: the significant difference goes against the prediction "
                    f"({observed}), so the verdict must be 'not_supported'"
                )
        elif f.verdict == "supported":
            p = comp.get("p_adjusted")
            problems.append(
                f"{f.hypothesis_id}: 'supported' needs a significant result, but the adjusted p-value is "
                + (f"{p:.4g}" if isinstance(p, float) else "unavailable")
            )
    if problems:
        return CheckResult(False, "; ".join(problems[:6]) + ".", {"problems": problems})
    return CheckResult(True, "Every verdict agrees with its test and direction.")


def analysis_no_unsupported_significance(
    d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]
) -> CheckResult:
    from app.agents.analysis import analysis_texts

    comparisons: Mapping[str, Mapping[str, Any]] = ctx.get("comparisons") or {}
    mapping: Mapping[str, list[str]] = ctx.get("mapping") or {}
    significant = [c for c in comparisons.values() if c.get("significant")]
    sig_terms = {t for c in significant for t in _metric_terms(c["metric"])}
    sig_terms |= {
        h.lower() for h, ids in mapping.items() if any(comparisons.get(i, {}).get("significant") for i in ids)
    }
    all_terms = {t for c in comparisons.values() for t in _metric_terms(c["metric"])}
    all_terms |= {h.lower() for h in mapping}
    finding_comp = {
        f"finding {i} ({f.hypothesis_id})": f.comparison_id for i, f in enumerate(d.findings, start=1)
    }
    problems: list[str] = []
    for field, text in analysis_texts(d).items():
        for sentence in _sentences(text):
            if not _positive_significance(sentence):
                continue
            low = sentence.lower()
            if field in finding_comp:
                comp = comparisons.get(finding_comp[field], {})
                mentioned_sig = any(t in low for t in sig_terms)
                if not comp.get("significant") and not mentioned_sig:
                    problems.append(
                        f"{field} claims significance for a non-significant comparison: {sentence[:120]!r}"
                    )
                continue
            if not significant:
                problems.append(
                    f"{field} claims significance but no comparison is significant: {sentence[:120]!r}"
                )
            elif not any(t in low for t in sig_terms):
                named_other = any(t in low for t in all_terms)
                problems.append(
                    f"{field} claims significance "
                    + (
                        "for a non-significant result"
                        if named_other
                        else "without naming the significant result"
                    )
                    + f": {sentence[:120]!r}"
                )
    if problems:
        return CheckResult(False, "; ".join(problems[:5]) + ".", {"problems": problems})
    return CheckResult(True, "Significance is claimed only where the adjusted p-value is below alpha.")


def analysis_requires_successful_run(
    d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]
) -> CheckResult:
    status = ctx.get("execution_status")
    if status != "succeeded":
        return CheckResult(False, f"The full run {status or 'is missing'}; there are no results to analyse.")
    return CheckResult(True, "The full run succeeded and results.json passed validation.")


def analysis_covers_hypotheses(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    mapping: Mapping[str, list[str]] = ctx.get("mapping") or {}
    covered = {f.hypothesis_id for f in d.findings}
    missing = sorted(h for h, ids in mapping.items() if ids and h not in covered)
    if missing:
        return CheckResult(False, f"No finding for {', '.join(missing)}.", {"missing": missing})
    return CheckResult(True, "Every testable hypothesis has a finding.")


def analysis_states_limitations(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if not [x for x in d.limitations if x.strip()]:
        warned = bool(ctx.get("warnings"))
        return CheckResult(
            False,
            "No limitations are listed" + (" although the statistics carry warnings." if warned else "."),
        )
    return CheckResult(True, f"{len(d.limitations)} limitation(s) stated.")


def statistics_enough_units(s: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    need = int(params.get("min_units", 5))
    weak = [c for c in s.get("comparisons", []) if c.get("n", 0) < need]
    if weak:
        units = sorted({c["unit"] for c in weak})
        return CheckResult(
            False,
            f"{len(weak)} comparison(s) rest on fewer than {need} paired {'/'.join(units)}s "
            f"(e.g. {weak[0]['id']}, n = {weak[0]['n']}); a null result there says little.",
            {"comparisons": [c["id"] for c in weak]},
        )
    return CheckResult(True, f"Every comparison has at least {need} paired units.")


CHECKS.update(
    {
        "analysis_numbers_match": analysis_numbers_match,
        "analysis_verdicts_consistent": analysis_verdicts_consistent,
        "analysis_no_unsupported_significance": analysis_no_unsupported_significance,
        "analysis_requires_successful_run": analysis_requires_successful_run,
        "analysis_covers_hypotheses": analysis_covers_hypotheses,
        "analysis_states_limitations": analysis_states_limitations,
        "statistics_enough_units": statistics_enough_units,
    }
)


# ============================================================================ reports (Phase 8)

_AUTHOR_YEAR = re.compile(
    r"\b[A-Z][A-Za-z'\-]+(?: et al\.)?,? \(?(?:19|20)\d{2}[a-z]?\)"
    r"|\(\s*[A-Z][A-Za-z'\-]+(?: et al\.)?,\s*(?:19|20)\d{2}"
)
_NUMBERED = re.compile(r"\[\d+(?:\.\d+)?(?:\s*[,–-]\s*\d+(?:\.\d+)?)*\]")


def _is_interval(token: str) -> bool:
    numbers = re.findall(r"\d+(?:\.\d+)?", token)
    return any(n == "0" or "." in n for n in numbers)


_EVIDENCE_LABEL = re.compile(r"(?<![\w-])E\d{1,3}\b")
_SEARCH_BOUNDED = re.compile(
    r"no (?:prior|previous|existing|earlier) (?:work|research|stud(?:y|ies)|literature) (?:was |were )?found",
    re.I,
)


def report_citations_exist(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    from app.agents.report import report_texts
    from app.reports.references import cited_keys

    texts = report_texts(d)
    known = set(ctx.get("paper_keys") or ())
    unknown = [k for k in cited_keys(texts.values()) if k not in known]
    other: list[str] = []
    for name, text in texts.items():
        for pattern in (_AUTHOR_YEAR, _NUMBERED, _EVIDENCE_LABEL):
            for m in pattern.finditer(text or ""):
                if pattern is _NUMBERED and _is_interval(m.group(0)):
                    continue  # [0,1] is a range (e.g. min-max scaling), not a citation
                other.append(f"{name}: {m.group(0)!r}")
                break
    if unknown or other:
        parts = []
        if unknown:
            parts.append(f"unknown paper key(s) {', '.join(unknown)}")
        if other:
            parts.append("citations not written as keys (" + "; ".join(other[:4]) + ")")
        return CheckResult(False, "; ".join(parts) + ".", {"unknown": unknown, "other": other})
    return CheckResult(True, f"{len(cited_keys(texts.values()))} paper key(s) cited, all known.")


def report_numbers_traceable(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    from app.agents.report import report_texts
    from app.analysis.numbers import unmatched_numbers
    from app.reports.references import CITATION

    texts = {k: CITATION.sub("", v) for k, v in report_texts(d).items()}
    pct = ctx.get("percent_numbers")
    bad = unmatched_numbers(
        texts,
        set(ctx.get("allowed_numbers") or ()),
        ctx.get("p_values") or [],
        set(pct) if pct is not None else None,
        adjusted_p_values=[c.get("p_adjusted") for c in (ctx.get("comparisons") or {}).values()],
    )
    if bad:
        listing = "; ".join(f"{m.text!r} in {m.field}" for m in bad[:8])
        return CheckResult(
            False,
            f"{len(bad)} number(s) cannot be traced to the research record: {listing}.",
            {"unmatched": [{"text": m.text, "field": m.field} for m in bad]},
        )
    return CheckResult(True, "Every number traces to the statistics, design, papers or provenance.")


def report_sections_complete(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    from app.agents.report import SECTIONS

    min_words = int(params.get("min_words", 40))
    short = [label for name, label in SECTIONS if len((getattr(d, name) or "").split()) < min_words]
    problems = []
    if not d.title.strip():
        problems.append("the title is empty")
    if short:
        problems.append(f"too short or missing: {', '.join(short)} (fewer than {min_words} words)")
    abstract_words = len(d.abstract.split())
    if abstract_words > int(params.get("max_abstract_words", 300)):
        problems.append(f"the abstract has {abstract_words} words")
    if problems:
        return CheckResult(False, _sentence_case("; ".join(problems)) + ".", {"short": short})
    return CheckResult(True, "Title, abstract and all sections are present.")


def report_significance_consistent(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    from app.agents.report import report_texts
    from app.reports.references import CITATION

    comparisons: Mapping[str, Mapping[str, Any]] = ctx.get("comparisons") or {}
    significant = [c for c in comparisons.values() if c.get("significant")]
    sig_terms = {t for c in significant for t in _metric_terms(c["metric"])}
    sig_terms |= {t.lower() for t in ctx.get("significant_terms") or ()}
    problems = []
    for name, text in report_texts(d).items():
        for sentence in _sentences(text):
            if not _positive_significance(sentence):
                continue
            if CITATION.search(sentence):
                continue  # a cited paper's own finding; REP-008 judges it against that paper's evidence
            low = sentence.lower()
            if not significant:
                problems.append(f"{name}: {sentence[:120]!r} (no result was significant)")
            elif not any(t in low for t in sig_terms):
                problems.append(f"{name}: {sentence[:120]!r} (does not name a significant result)")
    if problems:
        return CheckResult(
            False,
            "Significance claimed beyond the analysis: " + "; ".join(problems[:4]) + ".",
            {"problems": problems},
        )
    return CheckResult(True, "Significance is claimed only for results the analysis found significant.")


def report_no_novelty(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    from app.agents.gaps import NOVELTY
    from app.agents.report import report_texts

    hits = []
    for name, text in report_texts(d).items():
        m = NOVELTY.search(_SEARCH_BOUNDED.sub("", text or ""))
        if m:
            hits.append(f'{name}: "{m.group(0)}"')
    if hits:
        return CheckResult(
            False,
            f"Novelty is claimed ({'; '.join(hits[:5])}); describe the evidence instead.",
            {"hits": hits},
        )
    return CheckResult(True, "No novelty is claimed.")


def report_sections_cite(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    from app.reports.references import cited_keys

    problems = []
    related = set(cited_keys([d.related_work]))
    if len(related) < 2:
        problems.append(f"related work cites {len(related)} paper(s)")
    gap_keys = set(ctx.get("gap_paper_keys") or ())
    if gap_keys and not gap_keys & set(cited_keys([d.research_gap])):
        problems.append(f"the gap section cites none of the gap's evidence ({', '.join(sorted(gap_keys))})")
    if problems:
        return CheckResult(False, _sentence_case("; ".join(problems)) + ".")
    return CheckResult(True, f"Related work cites {len(related)} papers; the gap cites its evidence.")


def report_analysis_checked(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if not ctx.get("analysis_rules_passed", False):
        return CheckResult(
            False, "The results analysis still fails a blocking rule; check its numbers before approving."
        )
    return CheckResult(True, "The analysis this report summarises passed its rules.")


CHECKS.update(
    {
        "report_citations_exist": report_citations_exist,
        "report_numbers_traceable": report_numbers_traceable,
        "report_sections_complete": report_sections_complete,
        "report_significance_consistent": report_significance_consistent,
        "report_no_novelty": report_no_novelty,
        "report_sections_cite": report_sections_cite,
        "report_analysis_checked": report_analysis_checked,
    }
)


# ============================================================================ controller (Phase 9)
# target: app.controller.snapshot.ReviewSnapshot


def _share(counts: dict[str, int], total: int) -> tuple[str, float]:
    if not counts or not total:
        return "", 0.0
    top = max(counts, key=lambda k: counts[k])
    return top, counts[top] / total


def ctl_venue_concentration(snap: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    from app.controller.snapshot import is_preprint

    venues = [p["venue"].strip() for p in snap.papers if p.get("venue") and not is_preprint(p["venue"])]
    if len(venues) < int(params.get("min_papers", 4)):
        return CheckResult(True, f"Too few peer-reviewed venues ({len(venues)}) to judge concentration.")
    counts: dict[str, int] = {}
    for v in venues:
        counts[v.lower()] = counts.get(v.lower(), 0) + 1
    top, share = _share(counts, len(venues))
    if share > float(params.get("max_share", 0.5)):
        return CheckResult(
            False,
            f"{share:.0%} of peer-reviewed papers come from one venue ({top}).",
            {"venue": top, "share": share},
        )
    return CheckResult(True, f"The largest venue supplies {share:.0%} of peer-reviewed papers.")


def ctl_author_concentration(snap: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    n = len(snap.papers)
    if n < int(params.get("min_papers", 4)):
        return CheckResult(True, f"Too few papers ({n}) to judge author concentration.")
    counts: dict[str, int] = {}
    for p in snap.papers:
        for a in {a.strip().lower() for a in p["authors"] if a.strip()}:
            counts[a] = counts.get(a, 0) + 1
    top, share = _share(counts, n)
    if share > float(params.get("max_share", 0.5)):
        return CheckResult(
            False,
            f"One author ({top}) is on {share:.0%} of the included papers.",
            {"author": top, "share": share},
        )
    return CheckResult(True, "No author is on more than half of the papers.")


def ctl_preprint_share(snap: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    from app.controller.snapshot import is_preprint

    n = len(snap.papers)
    if n < int(params.get("min_papers", 4)):
        return CheckResult(True, f"Too few papers ({n}) to judge the preprint share.")
    share = sum(1 for p in snap.papers if is_preprint(p.get("venue"))) / n
    if share > float(params.get("max_share", 0.6)):
        return CheckResult(False, f"{share:.0%} of the included papers are preprints.", {"share": share})
    return CheckResult(True, f"{share:.0%} of the included papers are preprints.")


def ctl_year_skew(snap: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    years = [p["year"] for p in snap.papers if p.get("year")]
    if len(years) < int(params.get("min_papers", 4)):
        return CheckResult(True, f"Too few dated papers ({len(years)}) to judge the year spread.")
    newest = max(years)
    if snap.year_now - newest > int(params.get("max_age", 5)):
        return CheckResult(False, f"The newest included paper is from {newest}.", {"newest": newest})
    counts: dict[str, int] = {}
    for y in years:
        counts[str(y)] = counts.get(str(y), 0) + 1
    top, share = _share(counts, len(years))
    if share > float(params.get("max_year_share", 0.8)):
        return CheckResult(
            False, f"{share:.0%} of the dated papers are from {top}.", {"year": top, "share": share}
        )
    return CheckResult(True, f"Papers span {min(years)}–{newest}.")


def ctl_positive_only(snap: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    limitations = snap.evidence_kinds.get("limitation_quote", 0)
    contradictions = sum(1 for c in snap.claims if c["type"] == "contradiction")
    if limitations == 0 and contradictions == 0:
        return CheckResult(False, "No author-stated limitation and no contradiction appear in the evidence.")
    return CheckResult(
        True, f"{limitations} verified limitation(s) and {contradictions} contradiction claim(s)."
    )


def ctl_database_spread(snap: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    dbs = {d for p in snap.papers for d in p["databases"]}
    failed = sorted({s["source"] for s in snap.searches if s["status"] != "ok"} - dbs)
    if len(dbs) < 2:
        return CheckResult(
            False,
            f"Included papers come only from {', '.join(sorted(dbs)) or 'no database'}"
            + (f"; searches failed in {', '.join(failed)}" if failed else "")
            + ".",
            {"databases": sorted(dbs), "failed": failed},
        )
    return CheckResult(True, f"Included papers come from {len(dbs)} databases.")


def ctl_enough_papers(snap: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    need = int(params.get("min_papers", 6))
    if len(snap.papers) < need:
        return CheckResult(
            False, f"Only {len(snap.papers)} paper(s) are included (at least {need} expected)."
        )
    return CheckResult(True, f"{len(snap.papers)} papers are included.")


def ctl_citation_coverage(snap: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if not snap.papers:
        return CheckResult(True, "No papers to cover.")
    cited = {pid for c in snap.claims for pid in c["papers"]}
    included = {p["id"] for p in snap.papers}
    share = len(cited & included) / len(included)
    if share < float(params.get("min_share", 0.5)):
        return CheckResult(False, f"Claims cite {share:.0%} of the included papers.", {"share": share})
    return CheckResult(True, f"Claims cite {share:.0%} of the included papers.")


def ctl_fulltext_share(snap: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if not snap.papers:
        return CheckResult(True, "No papers.")
    share = sum(1 for p in snap.papers if p["fulltext"] == "full_text") / len(snap.papers)
    if share < float(params.get("min_share", 0.5)):
        return CheckResult(
            False, f"Only {share:.0%} of the included papers were read in full text.", {"share": share}
        )
    return CheckResult(True, f"{share:.0%} of the included papers were read in full text.")


def ctl_plan_coverage(snap: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    if not snap.sub_questions:
        return CheckResult(True, "The plan has no sub-questions.")
    addressed = {q for c in snap.claims for q in c["sub_questions"]}
    missing = [q for q in snap.sub_questions if q not in addressed]
    share = 1 - len(missing) / len(snap.sub_questions)
    if share < float(params.get("min_share", 0.5)):
        return CheckResult(
            False,
            f"Only {share:.0%} of the plan's sub-questions are addressed; unaddressed: {', '.join(missing)}.",
            {"missing": missing, "share": share},
        )
    return CheckResult(True, f"{share:.0%} of the plan's sub-questions are addressed.", {"missing": missing})


CHECKS.update(
    {
        "ctl_venue_concentration": ctl_venue_concentration,
        "ctl_author_concentration": ctl_author_concentration,
        "ctl_preprint_share": ctl_preprint_share,
        "ctl_year_skew": ctl_year_skew,
        "ctl_positive_only": ctl_positive_only,
        "ctl_database_spread": ctl_database_spread,
        "ctl_enough_papers": ctl_enough_papers,
        "ctl_citation_coverage": ctl_citation_coverage,
        "ctl_fulltext_share": ctl_fulltext_share,
        "ctl_plan_coverage": ctl_plan_coverage,
    }
)


def within_token_budget(target: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    used, budget = int(ctx.get("used", 0)), int(ctx.get("budget", 0))
    if budget and used >= budget:
        return CheckResult(
            False,
            f"The run has used {used:,} of its {budget:,} model tokens; {ctx.get('stage')} cannot start. "
            "Raise RUN_TOKEN_BUDGET or start a new run.",
            {"used": used, "budget": budget},
        )
    return CheckResult(True, f"{used:,} of {budget:,} tokens used.")


CHECKS["within_token_budget"] = within_token_budget


def report_attributions_supported(d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]) -> CheckResult:
    judged = ctx.get("attributions")
    if judged is None:
        return CheckResult(
            True,
            "Attributions could not be judged this time (the judge was unavailable); "
            "review the citations yourself.",
            {"checked": False},
        )
    judged = [a for a in judged if a.get("keys")]  # REP-008: sentences that cite papers
    unsupported = [a for a in judged if a["verdict"] == "unsupported"]
    partial = [a for a in judged if a["verdict"] == "partially"]
    if unsupported:
        listing = "; ".join(
            f"{a['section']}: {a['sentence'][:110]!r} — {a['reason']}" for a in unsupported[:4]
        )
        return CheckResult(
            False,
            f"{len(unsupported)} cited sentence(s) are not supported by the cited evidence: {listing}.",
            {"attributions": judged},
        )
    return CheckResult(
        True,
        f"{len(judged)} cited sentence(s) judged against the evidence; {len(partial)} only partly supported.",
        {"attributions": judged, "checked": True},
    )


CHECKS["report_attributions_supported"] = report_attributions_supported


def report_experiment_claims_supported(
    d: Any, ctx: Mapping[str, Any], params: Mapping[str, Any]
) -> CheckResult:
    judged = ctx.get("attributions")
    if judged is None:
        return CheckResult(
            True,
            "Statements about the experiment could not be judged this time (the judge was unavailable); "
            "check them against the results yourself.",
            {"checked": False},
        )
    statements = [a for a in judged if not a.get("keys")]
    claims = [a for a in statements if a["verdict"] != "not_a_claim"]
    unsupported = [a for a in claims if a["verdict"] == "unsupported"]
    if unsupported:
        listing = "; ".join(
            f"{a['section']}: {a['sentence'][:110]!r} — {a['reason']}" for a in unsupported[:4]
        )
        return CheckResult(
            False,
            f"{len(unsupported)} statement(s) about the experiment are not in the record: {listing}.",
            {"statements": statements},
        )
    partial = sum(1 for a in claims if a["verdict"] == "partially")
    return CheckResult(
        True,
        f"{len(claims)} statement(s) about the experiment judged against the record; "
        f"{partial} only partly supported.",
        {"statements": statements, "checked": True},
    )


CHECKS["report_experiment_claims_supported"] = report_experiment_claims_supported
