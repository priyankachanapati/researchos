"""Phase 9 units (no database, no network): controller rules on crafted review snapshots, the token
budget, the attribution rule, the sandbox usage wrapper and the energy recommendations."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.agents.attribution import build_prompt, cited_sentences
from app.controller.snapshot import ReviewSnapshot, is_preprint
from app.energy.summary import recommendations
from app.sandbox.runner import USAGE_FILE, WRAPPER_SOURCE
from app.symbolic.engine import default_engine

from .test_report_units import CTX, FILLER, draft
from .test_report_units import rules as report_rules

ENGINE = default_engine()


def paper(i: int, **kw: Any) -> dict[str, Any]:
    base = {
        "id": f"p{i}",
        "title": f"Paper {i}",
        "venue": f"Venue {i}",
        "year": 2025,
        "authors": [f"Author {i}", f"Coauthor {i}"],
        "databases": ["arxiv", "openalex"],
        "fulltext": "full_text",
    }
    return {**base, **kw}


def healthy(**kw: Any) -> ReviewSnapshot:
    papers = [paper(i, year=2020 + i % 6) for i in range(8)]
    snap = ReviewSnapshot(
        papers=papers,
        searches=[
            {"source": "arxiv", "status": "ok", "results": 5},
            {"source": "openalex", "status": "ok", "results": 5},
        ],
        evidence_kinds={"finding_quote": 10, "limitation_quote": 3},
        claims=[
            {"type": "consensus", "papers": [p["id"] for p in papers[:5]], "sub_questions": ["Q1", "Q2"]},
            {"type": "contradiction", "papers": ["p5", "p6"], "sub_questions": ["Q3"]},
        ],
        sub_questions={"Q1": "a", "Q2": "b", "Q3": "c", "Q4": "d"},
        year_now=2026,
    )
    for k, v in kw.items():
        setattr(snap, k, v)
    return snap


def evaluate(snap: ReviewSnapshot) -> dict[str, Any]:
    return {e.rule.id: e for e in ENGINE.evaluate("controller_review", snap, {})}


def test_a_healthy_review_raises_no_findings() -> None:
    r = evaluate(healthy())
    assert all(e.passed for e in r.values()), {k: v.explanation for k, v in r.items() if not v.passed}
    assert is_preprint("arXiv") and is_preprint("bioRxiv preprint") and not is_preprint("ACL")


def test_each_bias_and_quality_problem_is_detected() -> None:
    eight = [paper(i) for i in range(8)]
    cases = {
        "CTL-BIAS-001": healthy(papers=[paper(i, venue="ACL" if i < 6 else "EMNLP") for i in range(8)]),
        "CTL-BIAS-002": healthy(papers=[paper(i, authors=["Ada Smith", f"X {i}"]) for i in range(8)]),
        "CTL-BIAS-003": healthy(papers=[paper(i, venue="arXiv") for i in range(8)]),
        "CTL-BIAS-004": healthy(papers=[paper(i, year=2018) for i in range(8)]),
        "CTL-BIAS-005": healthy(
            evidence_kinds={"finding_quote": 9},
            claims=[
                {"type": "consensus", "papers": ["p0", "p1", "p2", "p3"], "sub_questions": ["Q1", "Q2", "Q3"]}
            ],
        ),
        "CTL-BIAS-006": healthy(
            papers=[paper(i, databases=["arxiv"]) for i in range(8)],
            searches=[{"source": "semantic_scholar", "status": "error", "results": 0}],
        ),
        "CTL-QUAL-001": healthy(papers=eight[:4]),
        "CTL-QUAL-002": healthy(
            claims=[
                {"type": "consensus", "papers": ["p0"], "sub_questions": ["Q1", "Q2", "Q3"]},
                {"type": "contradiction", "papers": ["p1"], "sub_questions": []},
            ]
        ),
        "CTL-QUAL-003": healthy(
            papers=[
                paper(i, fulltext="pending" if i < 5 else "full_text", year=2020 + i % 6) for i in range(8)
            ]
        ),
        "CTL-DRIFT-001": healthy(
            claims=[
                {"type": "contradiction", "papers": [p["id"] for p in eight[:5]], "sub_questions": ["Q1"]}
            ]
        ),
    }
    for rule_id, snap in cases.items():
        r = evaluate(snap)
        failed = sorted(k for k, v in r.items() if not v.passed)
        assert rule_id in failed, (rule_id, {k: v.explanation for k, v in r.items()})
    assert (
        "searches failed in semantic_scholar" in evaluate(cases["CTL-BIAS-006"])["CTL-BIAS-006"].explanation
    )
    drift = evaluate(cases["CTL-DRIFT-001"])["CTL-DRIFT-001"]
    assert drift.blocking and drift.details["missing"] == ["Q2", "Q3", "Q4"]
    few = evaluate(cases["CTL-QUAL-001"])["CTL-QUAL-001"]
    assert few.blocking and few.rule.params["propose_plan_change"] is True
    # only quality/drift errors propose plan changes; bias findings are warnings with remedies
    assert {r.id for r in ENGINE.rules if r.params.get("propose_plan_change")} == {
        "CTL-QUAL-001",
        "CTL-DRIFT-001",
    }


def test_token_budget() -> None:
    (ok,) = ENGINE.evaluate("run_budget", None, {"used": 1000, "budget": 5000, "stage": "gaps"})
    (over,) = ENGINE.evaluate("run_budget", None, {"used": 5000, "budget": 5000, "stage": "gaps"})
    assert (
        ok.passed
        and over.blocking
        and "5,000 of its 5,000" in over.explanation
        and "RUN_TOKEN_BUDGET" in over.explanation
    )


def test_attribution_rule_and_prompt() -> None:
    texts = {
        "related_work": "Hybrid retrieval helps [P1]. It also hurts sometimes [P2, P1]. No citation here."
    }
    sentences = cited_sentences(texts)
    assert [(s.text, s.keys) for s in sentences] == [
        ("Hybrid retrieval helps [P1].", ["P1"]),
        ("It also hurts sometimes [P2, P1].", ["P2", "P1"]),
    ]
    prompt = build_prompt(sentences, CTX)
    assert '"P1"' in prompt and '"P2"' in prompt and "0. [related_work]" in prompt
    d = draft(related_work=f"Earlier work reports gains from hybrid retrieval [P1, P2]. {FILLER}")
    base = {
        "attributions": [
            {
                "section": "related_work",
                "sentence": "x [P1]",
                "keys": ["P1"],
                "verdict": "supported",
                "reason": "r",
            }
        ]
    }
    assert report_rules(d)["REP-008"].passed  # no judge: nothing to flag
    unsupported = [
        {
            "section": "related_work",
            "sentence": "Gains [P1].",
            "keys": ["P1"],
            "verdict": "unsupported",
            "reason": "P1 reports no gains",
        }
    ]
    from app.orchestration.report_stage import rule_context

    ctx = {**rule_context(CTX), "attributions": unsupported}
    (rep8,) = [e for e in ENGINE.evaluate("report", d, ctx) if e.rule.id == "REP-008"]
    assert rep8.blocking and "P1 reports no gains" in rep8.explanation
    ctx = {**rule_context(CTX), "attributions": None}
    (rep8,) = [e for e in ENGINE.evaluate("report", d, ctx) if e.rule.id == "REP-008"]
    assert rep8.passed and "could not be judged" in rep8.explanation
    ctx = {**rule_context(CTX), **base}
    (rep8,) = [e for e in ENGINE.evaluate("report", d, ctx) if e.rule.id == "REP-008"]
    assert rep8.passed and "1 cited sentence(s)" in rep8.explanation


def test_sandbox_usage_wrapper_measures_and_preserves_failures(tmp_path: Path) -> None:
    (tmp_path / "_researchos_run.py").write_text(WRAPPER_SOURCE)
    (tmp_path / "ok.py").write_text(
        "x = sum(i * i for i in range(200000))\nbuf = bytearray(30 * 1024 * 1024)\nprint('done')\n"
    )
    (tmp_path / "bad.py").write_text("raise ValueError('boom')\n")
    ok = subprocess.run(
        [sys.executable, "_researchos_run.py", "ok.py"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    usage = json.loads((tmp_path / USAGE_FILE).read_text())
    assert ok.returncode == 0 and "done" in ok.stdout
    assert usage["cpu_seconds"] > 0 and usage["peak_mem_mb"] > 20 and usage["wall_s"] >= 0
    bad = subprocess.run(
        [sys.executable, "_researchos_run.py", "bad.py"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 1 and "ValueError: boom" in bad.stderr  # failures still surface
    assert (tmp_path / USAGE_FILE).exists()


def test_recommendations_come_from_the_numbers() -> None:
    stages = [
        {"stage": "literature", "tokens": 70_000, "token_share": 0.7},
        {"stage": "report", "tokens": 30_000, "token_share": 0.3},
    ]
    by_model = {"groq/gpt-oss-120b": {"calls": 8}, "gemini/flash-lite": {"calls": 2}}
    totals = {"input_tokens": 80_000, "output_tokens": 20_000, "errors": 2, "calls": 10}
    recs = recommendations(
        stages, by_model, totals, 20_000, {"groq http_413": 2}, 100_000, [{"tokens": 90_000}]
    )
    text = " | ".join(r["text"] for r in recs)
    assert [r["kind"] for r in recs] == ["tokens", "repairs", "errors", "routing", "budget"]
    assert "literature stage used 70%" in text and "70,000 of 100,000" in text
    assert "Rule repairs used 20%" in text and "'groq http_413' (2×)" in text
    assert "2 of 10 calls were not answered by groq/gpt-oss-120b" in text and "90%" in text
    assert (
        recommendations(
            [], {}, {"input_tokens": 0, "output_tokens": 0, "errors": 0, "calls": 0}, 0, {}, None, []
        )
        == []
    )


def test_repeat_comparison_is_reported_per_metric() -> None:
    from app.evaluation.metrics import compare_results

    def results(lat: float) -> dict[str, Any]:
        return {
            "conditions": [
                {"name": c, "seed": s, "metrics": {"accuracy": 0.9, "latency_ms": lat}}
                for c in ("a", "b")
                for s in (1, 2)
            ]
        }

    same = compare_results(results(3.0), results(3.0))
    assert same["reproduced"] and same["identical"] == 8 and same["missing_in_repeat"] == 0
    timing = compare_results(results(3.0), results(3.3))
    assert not timing["reproduced"] and timing["per_metric"]["accuracy"]["reproduced_exactly"]
    assert not timing["per_metric"]["latency_ms"]["reproduced_exactly"]
    assert abs(timing["per_metric"]["latency_ms"]["max_rel_difference"] - 0.1) < 1e-9
    short = compare_results(results(3.0), {"conditions": results(3.0)["conditions"][:2]})
    assert short["missing_in_repeat"] == 4 and not short["reproduced"]


def test_experiment_claim_check_uses_computed_facts_only() -> None:
    """REP-009 (Phase 10): the record holds what was computed, never model-written prose."""
    from app.agents.attribution import _record

    ctx = {
        **CTX,
        "design": {
            **CTX["design"],
            "methodology": ["Train k-NN with k=5.", "For each dataset, run paired t-tests (α=0.05)."],
        },
        "analysis": {
            **CTX["analysis"],
            "interpretation": {"limitations": ["The two scalers were statistically indistinguishable."]},
        },
    }
    record = _record(ctx)
    assert record["setup"] == ["Train k-NN with k=5."]  # planned statistics left out
    assert "indistinguishable" not in json.dumps(record)  # analysis prose left out
    assert "never compared with each other" in record["how_tests_were_computed"]
    assert {c["id"] for c in record["tests_actually_computed"]} == {
        c["id"] for c in CTX["analysis"]["statistics"]["comparisons"]
    }
    texts = {
        "results": "Precision fell [P1]. The scalers did not differ. ",
        "introduction": "Retrieval matters.",
    }
    kinds = [(s.section, bool(s.keys)) for s in cited_sentences(texts, experiment=True)]
    assert kinds == [("results", True), ("results", False)]  # introduction is not an experiment section


def test_rep009_blocks_statements_not_in_the_record() -> None:
    from app.orchestration.report_stage import rule_context

    d = draft()

    def rep9(judged: Any) -> Any:
        (e,) = [
            e
            for e in ENGINE.evaluate("report", d, {**rule_context(CTX), "attributions": judged})
            if e.rule.id == "REP-009"
        ]
        return e

    stmt = {"section": "results", "keys": [], "reason": "r"}
    assert rep9(
        [
            {
                **stmt,
                "sentence": "The two scalers did not differ.",
                "verdict": "unsupported",
                "reason": "no such test",
            }
        ]
    ).blocking
    ok = rep9(
        [
            {**stmt, "sentence": "Accuracy rose.", "verdict": "supported"},
            {**stmt, "sentence": "Future work.", "verdict": "not_a_claim"},
        ]
    )
    assert ok.passed and "1 statement(s)" in ok.explanation
    assert rep9(None).passed and "could not be judged" in rep9(None).explanation
    cited_only = [
        {"section": "related_work", "keys": ["P1"], "sentence": "x", "verdict": "unsupported", "reason": "r"}
    ]
    assert rep9(cited_only).passed  # cited sentences belong to REP-008
