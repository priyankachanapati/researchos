"""Phase 7 units (no database, no network): statistics, number matching and the RES-* rules."""

from typing import Any

import numpy as np
import pytest
from scipy import stats  # type: ignore[import-untyped]

from app.agents.analysis import HypothesisFinding, ResultsAnalysisDraft, run_analysis_agent
from app.analysis.numbers import collect_values, unmatched_numbers
from app.analysis.statistics import (
    compute_statistics,
    design_alpha,
    hypothesis_comparisons,
    percent_sources,
)
from app.experiments.contract import validate_results
from app.llm.client import CallRecord
from app.symbolic.engine import default_engine

from .orchestration.conftest import fake_design

ENGINE = default_engine()
DESIGN = fake_design()


def per_item_results(
    control: list[float], treatment: list[float], seeds: tuple[int, ...] = (1,)
) -> dict[str, Any]:
    rows = []
    for seed in seeds:
        for name, vals in (("dense_only", control), ("rrf", treatment)):
            rows.append(
                {
                    "name": name,
                    "seed": seed,
                    "metrics": {"accuracy": float(np.mean(vals))},
                    "per_item": {f"q{i}": {"accuracy": v} for i, v in enumerate(vals)},
                }
            )
    return {"conditions": rows}


def seed_results(control: list[float], treatment: list[float]) -> dict[str, Any]:
    rows = []
    for seed, (c, t) in enumerate(zip(control, treatment, strict=True), start=1):
        rows += [
            {"name": "dense_only", "seed": seed, "metrics": {"accuracy": c}},
            {"name": "rrf", "seed": seed, "metrics": {"accuracy": t}},
        ]
    return {"conditions": rows}


# ----------------------------------------------------------------------------- statistics


def test_paired_t_test_over_items_matches_scipy() -> None:
    rng = np.random.default_rng(0)
    control = list(np.round(rng.uniform(0.4, 0.8, 30), 3))
    treatment = [round(c + 0.05 + d, 3) for c, d in zip(control, rng.normal(0, 0.03, 30), strict=True)]
    s = compute_statistics(DESIGN, per_item_results(control, treatment, seeds=(1, 2)))
    (c,) = s["comparisons"]
    ref = stats.ttest_rel(treatment, control)
    assert c["unit"] == "item" and c["n"] == 30 and c["test"] == "paired t-test"
    assert c["p_value"] == pytest.approx(ref.pvalue, rel=1e-5) and c["statistic"] == pytest.approx(
        ref.statistic, rel=1e-5
    )
    assert c["significant"] and c["direction"] == "higher" and c["treatment_better"] is True
    assert c["difference_ci95_low"] < c["mean_difference"] < c["difference_ci95_high"]
    assert "wilcoxon_p" in c and s["warnings"] == []


def test_binary_items_use_exact_mcnemar() -> None:
    control = [1, 0, 0, 1, 0, 1, 0, 0, 1, 0, 0, 0]
    treatment = [1, 1, 1, 1, 1, 1, 0, 1, 1, 1, 0, 1]
    (c,) = compute_statistics(DESIGN, per_item_results(control, treatment))["comparisons"]
    assert c["test"] == "McNemar exact test" and c["discordant"] == {"control_only": 0, "treatment_only": 6}
    assert c["p_value"] == pytest.approx(stats.binomtest(6, 6, 0.5).pvalue)


def test_seed_level_fallback_is_flagged_and_holm_adjusts() -> None:
    design = fake_design(
        metrics=[
            {"name": "accuracy", "definition": "share correct", "higher_is_better": True},
            {"name": "latency_ms", "definition": "time", "higher_is_better": False},
        ]
    )
    rows = []
    for seed, (a_c, a_t, l_c, l_t) in enumerate(
        [(0.8, 0.9, 1.0, 3.1), (0.81, 0.86, 1.1, 3.3), (0.79, 0.88, 0.9, 3.0)], 1
    ):
        rows += [
            {"name": "dense_only", "seed": seed, "metrics": {"accuracy": a_c, "latency_ms": l_c}},
            {"name": "rrf", "seed": seed, "metrics": {"accuracy": a_t, "latency_ms": l_t}},
        ]
    s = compute_statistics(design, {"conditions": rows})
    acc, lat = s["comparisons"]
    assert acc["unit"] == "seed" and acc["n"] == 3
    assert sorted([acc["p_adjusted"], lat["p_adjusted"]])[1] >= max(acc["p_value"], lat["p_value"])
    assert min(acc["p_adjusted"], lat["p_adjusted"]) == pytest.approx(2 * min(acc["p_value"], lat["p_value"]))
    assert lat["direction"] == "higher" and lat["treatment_better"] is False  # slower is worse
    assert any("seed-level" in w for w in s["warnings"])
    assert any("per-item test" in w for w in s["warnings"]) is False  # design says "paired t-test"
    per_query = compute_statistics(
        {**design, "statistical_test": "Paired t\u2011test on per\u2011query values"}, {"conditions": rows}
    )
    assert any("names a per-item test" in w and "accuracy, latency_ms" in w for w in per_query["warnings"])
    assert not ENGINE.evaluate("result_statistics", s, {})[0].passed  # RES-007 warns


def test_degenerate_inputs() -> None:
    same = compute_statistics(DESIGN, seed_results([0.8, 0.8, 0.8], [0.8, 0.8, 0.8]))
    assert same["comparisons"][0]["test"] == "none" and not same["comparisons"][0]["significant"]
    assert any("same value" in w for w in same["warnings"])
    one = compute_statistics(DESIGN, seed_results([0.8], [0.9]))["comparisons"][0]
    assert one["test"] is None and one["p_value"] is None and "no test" in one["note"]
    const = compute_statistics(DESIGN, seed_results([0.1, 0.2, 0.3], [0.2, 0.3, 0.4]))["comparisons"][0]
    assert const["test"] == "none" and "same amount" in const["note"]
    assert design_alpha({"statistical_test": "Wilcoxon, α = 0.01"}) == 0.01
    assert design_alpha({"statistical_test": "t-test"}) == 0.05
    assert hypothesis_comparisons(DESIGN, same) == {"H1": ["rrf_vs_dense_only:accuracy"]}


def test_contract_accepts_and_checks_per_item() -> None:
    assert validate_results(per_item_results([0.5, 1], [1, 1]), DESIGN) == []
    bad = per_item_results([0.5, 1], [1, 1])
    bad["conditions"][0]["per_item"]["q0"] = {"f1": 1.0}
    assert "undeclared metric 'f1'" in validate_results(bad, DESIGN)[0]
    bad["conditions"][0]["per_item"] = [1, 2]
    assert "keyed by item id" in validate_results(bad, DESIGN)[0]


# ----------------------------------------------------------------------------- number matching


def test_number_matching() -> None:
    allowed = collect_values(
        {"m": 0.048387, "pct": 4.8387, "n": 62, "ratio": 9.2, "c": 0.9677, "p": 0.0035, "level": 0.95},
    )
    text = "Coverage fell by 0.048 (4.8%, 95% CI) over 62 questions; latency rose 9x; coverage_at_10 for H1 was 0.97."
    assert unmatched_numbers({"t": text}, allowed, [0.0035]) == []
    bad = unmatched_numbers(
        {"t": "Coverage was 1 and accuracy 0.93, p < 0.001; 12% better."}, allowed, [0.0035]
    )
    assert [m.text for m in bad] == ["1", "0.93", "< 0.001", "12%"]
    assert unmatched_numbers({"t": "p < 0.01"}, allowed, [0.0035]) == []
    level = {0.95, 0.5}
    assert unmatched_numbers({"t": "a 95\u202f% CI and 95 percent interval"}, {0.95}, [], level) == []
    assert [m.text for m in unmatched_numbers({"t": "95 alone, 0.95 ok, 50 percent"}, {0.95}, [], level)] == [
        "95"
    ]
    assert collect_values({"title": "Top-10 retrieval with k=60"}) >= {10.0, 60.0}


# ----------------------------------------------------------------------------- RES rules


def context(stats_: dict[str, Any], results: dict[str, Any], status: str = "succeeded") -> dict[str, Any]:
    allowed = collect_values(results)
    collect_values(stats_, allowed)
    collect_values(DESIGN, allowed)
    return {
        "allowed_numbers": allowed,
        "p_values": [c["p_value"] for c in stats_["comparisons"] if c.get("p_value") is not None],
        "comparisons": {c["id"]: c for c in stats_["comparisons"]},
        "mapping": hypothesis_comparisons(DESIGN, stats_),
        "percent_numbers": percent_sources(stats_, results),
        "execution_status": status,
        "warnings": stats_["warnings"],
    }


NOT_SIG = seed_results([0.80, 0.82, 0.79], [0.81, 0.80, 0.82])  # no real difference
CID = "rrf_vs_dense_only:accuracy"


def draft(
    verdict: str = "inconclusive", text: str = "The difference was not statistically significant.", **kw: Any
) -> ResultsAnalysisDraft:
    return ResultsAnalysisDraft(
        summary=kw.pop("summary", "Fusion and dense retrieval were compared on accuracy."),
        findings=[
            HypothesisFinding(
                hypothesis_id="H1",
                comparison_id=kw.pop("comparison_id", CID),
                expected_direction="increase",
                verdict=verdict,  # type: ignore[arg-type]
                interpretation=text,
            )
        ],
        unexpected_outcomes=[],
        limitations=kw.pop("limitations", ["Three seeds give the test little power."]),
        conclusions=kw.pop("conclusions", ["No difference in accuracy was detected."]),
    )


def evaluate(
    d: ResultsAnalysisDraft, results: dict[str, Any] = NOT_SIG, status: str = "succeeded"
) -> dict[str, Any]:
    s = compute_statistics(DESIGN, results)
    return {e.rule.id: e for e in ENGINE.evaluate("result_analysis", d, context(s, results, status))}


def test_faithful_analysis_passes_every_rule() -> None:
    s = compute_statistics(DESIGN, NOT_SIG)
    c = s["comparisons"][0]
    text = f"Accuracy was {c['treatment_mean']:.3f} against {c['control_mean']:.3f}; not statistically significant."
    r = evaluate(draft(text=text))
    assert all(e.passed for e in r.values()), {k: v.explanation for k, v in r.items() if not v.passed}


def test_fabricated_number_is_rejected() -> None:
    r = evaluate(draft(text="Fusion raised accuracy to 0.93, a 12% gain."))
    assert r["RES-001"].blocking
    assert [u["text"] for u in r["RES-001"].details["unmatched"]] == ["0.93", "12%"]


def test_verdicts_must_follow_the_test() -> None:
    assert evaluate(draft(verdict="supported"))["RES-002"].blocking  # not significant
    assert evaluate(draft(comparison_id="nope"))["RES-002"].blocking
    big = per_item_results([0.1] * 10 + [0.2] * 10, [0.9] * 10 + [0.95] * 10)
    sig_ok = evaluate(draft(verdict="supported", text="Accuracy rose; the difference is significant."), big)
    assert sig_ok["RES-002"].passed and sig_ok["RES-003"].passed
    assert evaluate(draft(verdict="inconclusive"), big)["RES-002"].blocking  # significant & predicted


def test_significance_claims_need_significance() -> None:
    claim = evaluate(draft(text="Fusion significantly improved accuracy."))
    assert claim["RES-003"].blocking
    summary = evaluate(draft(summary="The results show a statistically significant effect."))
    assert summary["RES-003"].blocking
    negated = evaluate(draft(text="The difference did not reach significance and was not significant."))
    assert negated["RES-003"].passed
    neutral = evaluate(draft(limitations=["Significance testing over three seeds has little power."]))
    assert neutral["RES-003"].passed


def test_failed_run_and_warnings() -> None:
    assert evaluate(draft(), status="failed")["RES-004"].blocking
    r = evaluate(draft(limitations=[], comparison_id=CID))
    assert not r["RES-006"].passed and not r["RES-006"].blocking
    empty = ResultsAnalysisDraft(
        summary="x", findings=[], unexpected_outcomes=[], limitations=["l"], conclusions=[]
    )
    assert not evaluate(empty)["RES-005"].passed and not evaluate(empty)["RES-005"].blocking


class ScriptedLLM:
    model = "fake"

    def __init__(self, drafts: list[ResultsAnalysisDraft]) -> None:
        self.drafts = drafts
        self.prompts: list[str] = []

    async def parse(
        self, *, schema: Any, system: str, user: str, agent: str, purpose: str, meter: Any
    ) -> Any:
        self.prompts.append(user)
        await meter(CallRecord(agent, purpose, "fake", "fake", "h", 1, "ok"))
        return self.drafts[len(self.prompts) - 1]


async def test_agent_repairs_a_fabricated_draft() -> None:
    s = compute_statistics(DESIGN, NOT_SIG)
    llm = ScriptedLLM([draft(text="Accuracy improved by 7%."), draft()])

    async def meter(_: CallRecord) -> None:
        return None

    res = await run_analysis_agent(
        llm=llm,  # type: ignore[arg-type]
        rules=ENGINE,
        meter=meter,
        design=DESIGN,
        statistics=s,
        mapping=hypothesis_comparisons(DESIGN, s),
        notes="",
        context=context(s, NOT_SIG),
    )
    assert res.repairs == [["RES-001"]] and res.passed
    assert "RES-001" in llm.prompts[1] and "'7%'" in llm.prompts[1]


def test_contract_rejects_repeated_condition_seed() -> None:
    """Found live (Phase 9): one entry per dataset for the same (condition, seed) would be overwritten."""
    rows = [
        {"name": n, "seed": 1, "metrics": {"accuracy": 0.9}, "per_item": {"0": {"accuracy": 1.0}}}
        for n in ("dense_only", "rrf", "dense_only", "rrf")
    ]
    problems = validate_results({"conditions": rows}, DESIGN)
    assert len(problems) == 2 and "repeats condition 'dense_only' with seed 1" in problems[0]
    assert "'<dataset>/fold<k>'" in problems[0]
