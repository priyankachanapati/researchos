"""Symbolic rule catalogue: every rule's pass/fail behaviour and explanation."""

from typing import Any

import pytest

from app.agents.planning import ResearchPlanDraft, required_stages
from app.symbolic.engine import RuleEngine, default_engine, load_rules

from .conftest import valid_plan

ENGINE = default_engine()


def evaluate(plan: dict[str, Any], domain: str = "ai_ml", question: str | None = None) -> dict[str, Any]:
    draft = ResearchPlanDraft.model_validate(plan)
    ctx = {
        "domain": domain,
        "question": question or draft.research_question,
        "required_stages": required_stages(domain),
    }
    return {e.rule.id: e for e in ENGINE.evaluate("research_plan", draft, ctx)}


def test_catalogue_is_well_formed() -> None:
    rules = load_rules()
    assert {r.id for r in rules} >= {f"PLAN-00{i}" for i in range(1, 9)} | {"APPROVAL-001"}
    assert all(r.severity in {"error", "warning"} and r.rationale and r.version >= 1 for r in rules)
    with pytest.raises(ValueError, match="unknown checks"):
        RuleEngine(rules, {})


def test_valid_plan_passes_everything() -> None:
    results = evaluate(valid_plan())
    assert len(results) == 8 and all(e.passed for e in results.values())


def test_uncovered_objective() -> None:
    p = valid_plan()
    p["objectives"].append({"id": "O3", "statement": "Orphan", "success_criteria": ["x"]})
    e = evaluate(p)["PLAN-001"]
    assert not e.passed and e.blocking and e.details["uncovered"] == ["O3"] and "O3" in e.explanation


def test_dangling_and_duplicate_references() -> None:
    p = valid_plan()
    p["stages"][0]["objective_ids"].append("O9")
    p["objectives"].append(dict(p["objectives"][0]))
    e = evaluate(p)["PLAN-002"]
    assert not e.passed and e.details["duplicates"] == ["O1"] and "literature→O9" in e.details["dangling"]


@pytest.mark.parametrize(
    ("mutate", "fragment"),
    [
        (lambda p: p["stages"].pop(), "missing report"),
        (lambda p: p["stages"].reverse(), "out of order"),
        (lambda p: p["stages"].append(dict(p["stages"][0])), "duplicated literature"),
    ],
)
def test_stage_sequence(mutate, fragment: str) -> None:  # type: ignore[no-untyped-def]
    p = valid_plan()
    mutate(p)
    e = evaluate(p)["PLAN-003"]
    assert not e.passed and fragment in e.explanation


def test_literature_only_projects_cannot_plan_code() -> None:
    e = evaluate(valid_plan("ai_ml"), domain="general")["PLAN-003"]
    assert not e.passed and "not allowed for this research type" in e.explanation
    assert evaluate(valid_plan("general"), domain="general")["PLAN-003"].passed


@pytest.mark.parametrize(
    "queries", [["a b c", "d e f"], ["same q", "Same Q", "third"], ["ok one", "ok two", "x"]]
)
def test_search_queries(queries: list[str]) -> None:
    p = valid_plan()
    p["search_queries"] = queries
    assert not evaluate(p)["PLAN-004"].passed


def test_objectives_need_criteria() -> None:
    p = valid_plan()
    p["objectives"][1]["success_criteria"] = ["  "]
    e = evaluate(p)["PLAN-005"]
    assert not e.passed and e.details["missing_criteria"] == ["O2"]


def test_question_drift_is_a_warning() -> None:
    p = valid_plan()
    p["research_question"] = "What is the best pizza topping?"
    e = evaluate(p, question="Does hybrid retrieval improve RAG answer faithfulness?")["PLAN-006"]
    assert not e.passed and not e.blocking and "faithfulness" in e.details["missing_terms"]


def test_resources_fit_type() -> None:
    p = valid_plan()
    p["resources"] = [{"type": "library", "name": "x", "purpose": "y"}]
    assert evaluate(p)["PLAN-007"].details["missing"] == ["dataset"]
    g = valid_plan("general")
    g["resources"].append({"type": "compute", "name": "GPU", "purpose": "train"})
    assert not evaluate(g, domain="general")["PLAN-007"].passed


def test_risks_and_outcomes() -> None:
    p = valid_plan()
    p["risks"] = [{"risk": "x", "mitigation": " "}]
    assert not evaluate(p)["PLAN-008"].passed


def test_approval_rule() -> None:
    ok = ENGINE.evaluate("approval_decision", None, {"decision": "approve", "failing_rules": []})
    blocked = ENGINE.evaluate(
        "approval_decision", None, {"decision": "approve", "failing_rules": ["PLAN-003"]}
    )
    revise = ENGINE.evaluate(
        "approval_decision", None, {"decision": "request_revision", "failing_rules": ["PLAN-003"]}
    )

    def rule(evals, rid):  # type: ignore[no-untyped-def]
        return next(e for e in evals if e.rule.id == rid)

    assert rule(ok, "APPROVAL-001").passed and rule(revise, "APPROVAL-001").passed
    blocked_rule = rule(blocked, "APPROVAL-001")
    assert blocked_rule.blocking and "PLAN-003" in blocked_rule.explanation
    assert rule(ok, "GAPSEL-001").passed  # not a gap gate
