"""Gap taxonomy, novelty-wording guard and gap rules (no database, no network)."""

from types import SimpleNamespace
from typing import Any

import pytest

from app.agents.gaps import (
    GapDraft,
    GapEvidence,
    GapSetDraft,
    NoveltyCheck,
    assign_type,
    cite_labels,
    drop_uncited,
    remove_novelty_claims,
)
from app.symbolic.engine import default_engine

ENGINE = default_engine()


def ev(
    label: str, paper: str, kind: str = "finding_quote", stated: bool = False, year: int = 2025
) -> GapEvidence:
    return GapEvidence(label, f"id-{label}", paper, f"Ref {paper}", year, kind, "text", stated)


EVIDENCE = {
    "E1": ev("E1", "p1", "limitation_quote", stated=True),
    "E2": ev("E2", "p2"),
    "E3": ev("E3", "p3"),
    "E4": ev("E4", "p1"),
}


def gap(supporting: list[str], **kw: Any) -> GapDraft:
    base = {
        "title": "t",
        "description": "d.",
        "rationale": "r.",
        "proposed_type": "inferred",
        "sub_question_ids": [],
        "supporting": supporting,
        "counter": [],
        "search_queries": ["q"],
    }
    return GapDraft.model_validate({**base, **kw})


def search(ok: list[str], addressing: int = 0, judged: bool = True, partial: int = 0) -> NoveltyCheck:
    relations = ["addresses"] * addressing + ["partially"] * partial + ["unrelated"]
    results = [{"title": f"r{i}", "relation": rel} for i, rel in enumerate(relations)]
    return NoveltyCheck(["q"], ok, [], "2026-12-23", results, judged)


@pytest.mark.parametrize(
    ("supporting", "check", "expected"),
    [
        (["E2", "E3"], search(["arxiv", "openalex"]), "no_prior_work_found"),
        (["E2", "E3"], search(["arxiv"]), "candidate"),  # only one database answered
        (["E2", "E3"], search(["arxiv", "openalex"], partial=1), "candidate"),  # related work exists nearby
        (["E2", "E3"], search(["arxiv", "openalex"], addressing=1), "inferred"),  # addressed by a result
        (["E1", "E2"], search(["arxiv", "openalex"], addressing=1), "author_reported"),
        (["E1"], search(["arxiv", "openalex"]), "author_reported"),  # one paper: not recurrent
        (["E2"], search(["arxiv", "openalex"]), "inferred"),
        (["E2", "E3"], search(["arxiv", "openalex"], judged=False), "inferred"),  # judgement unavailable
        (["E2", "E3"], search([]), "inferred"),  # every database failed
        (
            ["E1", "E4"],
            search(["arxiv", "openalex"]),
            "author_reported",
        ),  # same paper twice is not recurrence
    ],
)
def test_taxonomy_is_decided_by_evidence(supporting: list[str], check: NoveltyCheck, expected: str) -> None:
    gap_type, reason, facts = assign_type(gap(supporting, proposed_type="candidate"), EVIDENCE, check)
    assert gap_type == expected, reason
    final = SimpleNamespace(gap_type=gap_type, facts=facts, recency={"latest_supporting_year": 2025})
    results = {e.rule.id: e for e in ENGINE.evaluate("research_gap", final, {"current_year": 2026})}
    # the rule-derived type always satisfies the taxonomy rules
    assert not any(results[r].blocking for r in ("GAP-002", "GAP-003", "GAP-004"))
    if gap_type == "no_prior_work_found":
        assert "not a claim of novelty" in reason and "2026-12-23" in reason


def test_taxonomy_rules_reject_unsupported_labels() -> None:
    bad = SimpleNamespace(
        gap_type="no_prior_work_found",
        facts={
            "supporting_papers": 1,
            "author_stated_quotes": [],
            "addressing_results": 0,
            "partial_results": 1,
            "search_sources_ok": ["arxiv"],
            "searched_at": "2026-12-23",
        },
        recency={"latest_supporting_year": 2019},
    )
    r = {e.rule.id: e for e in ENGINE.evaluate("research_gap", bad, {"current_year": 2026})}
    assert r["GAP-003"].blocking and r["GAP-004"].blocking
    assert not r["GAP-006"].passed and not r["GAP-006"].blocking  # stale evidence is a warning
    author = SimpleNamespace(gap_type="author_reported", facts={"author_stated_quotes": []}, recency={})
    assert {e.rule.id: e for e in ENGINE.evaluate("research_gap", author, {})}["GAP-002"].blocking


def test_novelty_wording_is_blocked_then_removed() -> None:
    draft = GapSetDraft(
        summary="Fusion is studied. This is a novel area.",
        gaps=[
            gap(
                ["E2"],
                title="A novel metric",
                description="Faithfulness is rarely measured. It has never been studied.",
            ),
            gap(
                ["E3"],
                title="Latency at scale",
                rationale="We are the first to note this. Two papers mention it.",
            ),
        ],
    )
    r = {e.rule.id: e for e in ENGINE.evaluate("gap_set", draft, {"known_labels": set(EVIDENCE)})}
    assert r["GAP-005"].blocking and r["GAP-001"].passed and r["GAP-007"].passed
    actions = remove_novelty_claims(draft)
    assert {a["field"] for a in actions} == {"title", "description", "rationale"}
    assert draft.gaps[0].description == "Faithfulness is rarely measured."
    assert draft.gaps[1].rationale == "Two papers mention it." and "novel" not in draft.gaps[0].title.lower()
    assert draft.summary == "Fusion is studied."
    assert ENGINE.evaluate("gap_set", draft, {"known_labels": set(EVIDENCE)})[1].passed  # GAP-005 now passes


def test_uncited_gaps_are_dropped_and_unknown_labels_removed() -> None:
    draft = GapSetDraft(summary="s", gaps=[gap(["E2", "E99"], counter=["E77"]), gap(["E999"])])
    actions = drop_uncited(draft, set(EVIDENCE))
    assert len(draft.gaps) == 1 and draft.gaps[0].supporting == ["E2"] and draft.gaps[0].counter == []
    assert [a["action"] for a in actions] == [
        "dropped_unknown_evidence",
        "dropped_unknown_evidence",
        "removed_uncited_gap",
    ]
    one = {e.rule.id: e for e in ENGINE.evaluate("gap_set", draft, {"known_labels": set(EVIDENCE)})}
    assert not one["GAP-007"].passed and not one["GAP-007"].blocking  # a single gap is a warning


def test_gap_selection_rule() -> None:
    def check(ctx: dict[str, Any]) -> Any:
        return {
            e.rule.id: e for e in ENGINE.evaluate("approval_decision", None, {"failing_rules": [], **ctx})
        }["GAPSEL-001"]

    assert check({"gate": "gap", "decision": "approve", "gap_ids": ["a"], "selected_gap_id": None}).blocking
    assert check({"gate": "gap", "decision": "approve", "gap_ids": ["a"], "selected_gap_id": "b"}).blocking
    assert check({"gate": "gap", "decision": "approve", "gap_ids": ["a"], "selected_gap_id": "a"}).passed
    assert check({"gate": "gap", "decision": "request_revision", "gap_ids": ["a"]}).passed
    assert check({"gate": "plan", "decision": "approve"}).passed


def test_internal_labels_become_paper_references() -> None:
    text = "RAGVUE defines metrics (E1-E3), yet E4 and E2 do not report them; see E99."
    out = cite_labels(text, EVIDENCE)
    assert (
        out
        == "RAGVUE defines metrics (Ref p1; Ref p2; Ref p3), yet (Ref p1) and (Ref p2) do not report them; "
        "see (evidence)."
    )
    assert cite_labels("No labels here.", EVIDENCE) == "No labels here."
