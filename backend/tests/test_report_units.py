"""Phase 8 units (no database, no network): deterministic references, REP-* rules, export, repair."""

import io
import zipfile
from typing import Any

from app.agents.report import ReportDraft, run_report_agent
from app.llm.client import CallRecord
from app.orchestration.report_stage import rule_context
from app.reports.document import build_blocks, render_docx, render_html, render_pdf
from app.reports.references import (
    build_references,
    cited_keys,
    format_authors,
    number_citations,
    render_reference,
)
from app.symbolic.engine import default_engine

ENGINE = default_engine()

PAPERS = {
    "P1": {
        "key": "P1",
        "id": "a",
        "title": "Dense retrieval at scale",
        "authors": [{"name": "David Kim"}, {"name": "Sara Lee"}],
        "year": 2023,
        "venue": "ACL",
        "doi": "10.1/abc",
        "arxiv_id": None,
        "url": None,
    },
    "P2": {
        "key": "P2",
        "id": "b",
        "title": "Hybrid search for code docs.",
        "authors": [{"name": "Ana Ruiz"}],
        "year": 2024,
        "venue": None,
        "doi": None,
        "arxiv_id": "2401.00001",
        "url": None,
    },
    "P3": {
        "key": "P3",
        "id": "c",
        "title": "Reciprocal rank fusion revisited",
        "authors": [],
        "year": None,
        "venue": None,
        "doi": None,
        "arxiv_id": None,
        "url": "https://example.org/rrf",
    },
}

STATS = {
    "alpha": 0.05,
    "confidence_level": 0.95,
    "correction": "Holm",
    "control": "dense_only",
    "treatments": ["rrf"],
    "metrics": ["precision_at_10", "avg_latency_ms"],
    "design_test": "paired t-test",
    "warnings": [],
    "hypothesis_comparisons": {
        "H1": ["rrf_vs_dense_only:precision_at_10"],
        "H2": ["rrf_vs_dense_only:avg_latency_ms"],
    },
    "descriptives": [
        {
            "condition": c,
            "metric": m,
            "unit": "item",
            "n": 62,
            "mean": mean,
            "sd": 0.1,
            "ci95_low": mean - 0.02,
            "ci95_high": mean + 0.02,
            "seed_values": {},
            "seed_mean": mean,
        }
        for c, m, mean in [
            ("dense_only", "precision_at_10", 0.55),
            ("rrf", "precision_at_10", 0.479),
            ("dense_only", "avg_latency_ms", 5.52),
            ("rrf", "avg_latency_ms", 9.0),
        ]
    ],
    "comparisons": [
        {
            "id": "rrf_vs_dense_only:precision_at_10",
            "metric": "precision_at_10",
            "control": "dense_only",
            "treatment": "rrf",
            "unit": "item",
            "n": 62,
            "control_mean": 0.55,
            "treatment_mean": 0.479032,
            "mean_difference": -0.070968,
            "difference_ci95_low": -0.109,
            "difference_ci95_high": -0.033,
            "test": "paired t-test",
            "p_value": 0.00046,
            "p_adjusted": 0.00092,
            "significant": True,
            "direction": "lower",
            "higher_is_better": True,
            "treatment_better": False,
        },
        {
            "id": "rrf_vs_dense_only:avg_latency_ms",
            "metric": "avg_latency_ms",
            "control": "dense_only",
            "treatment": "rrf",
            "unit": "item",
            "n": 62,
            "control_mean": 5.52,
            "treatment_mean": 9.0,
            "mean_difference": 3.48,
            "difference_ci95_low": 3.38,
            "difference_ci95_high": 3.58,
            "test": "paired t-test",
            "p_value": 0.2,
            "p_adjusted": 0.2,
            "significant": False,
            "direction": "higher",
            "higher_is_better": False,
            "treatment_better": False,
        },
    ],
}

CTX: dict[str, Any] = {
    "project": {"title": "Hybrid retrieval"},
    "question": "Does fusion improve retrieval over API documentation?",
    "objectives": ["Compare dense and hybrid retrieval"],
    "papers": PAPERS,
    "databases": ["arxiv", "openalex"],
    "claims": [
        {
            "text": "Hybrid retrieval helps on keyword queries",
            "type": "consensus",
            "supporting": ["P1", "P2"],
            "contradicting": [],
        }
    ],
    "gap": {
        "title": "Claim-level faithfulness",
        "description": "d",
        "rationale": "r",
        "type": "inferred",
        "type_reason": "t",
        "evidence": [{"paper": "P2", "role": "supports", "quote": "q"}],
    },
    "design": {
        "title": "RRF vs dense",
        "budget": {"max_minutes": 10, "seeds": [42, 43, 44]},
        "datasets": [{"dataset_id": "researchos-kb-retrieval"}],
        "hypotheses": [{"id": "H1"}, {"id": "H2"}],
    },
    "design_version": 1,
    "code": {
        "version": 4,
        "entrypoint": "main.py",
        "notes": "",
        "documentation": [
            {
                "source": "LangChain docs",
                "section": "Retrieval",
                "url": "https://docs.example",
                "used_for": "RRF",
            }
        ],
    },
    "execution": {"id": "e", "provider": "e2b", "duration_ms": 16000, "timeout_s": 600, "notes": ""},
    "analysis": {
        "id": "x",
        "version": 4,
        "statistics": STATS,
        "interpretation": {"summary": "s", "limitations": ["proxy metrics"]},
        "rules_passed": True,
    },
    "run_seed": 1234,
}

FILLER = (
    "The comparison uses the approved design and the stored statistics, and every statement in this "
    "section can be traced to the research record kept by the platform for this project and its runs. "
    "Nothing here is estimated: the text restates the approved artifacts and names where each fact comes from."
)


def draft(**kw: str) -> ReportDraft:
    base = {
        "title": "Fusion versus dense retrieval",
        "abstract": f"We compare fusion with dense retrieval. {FILLER}",
        "introduction": f"The question concerns retrieval over documentation. {FILLER}",
        "related_work": f"Earlier work reports gains from hybrid retrieval [P1, P2]. {FILLER}",
        "research_gap": f"The gap is supported by reviewed evidence [P2]. {FILLER}",
        "methodology": f"Three seeds and 62 questions were used. {FILLER}",
        "results": f"Precision was 0.479 for fusion against 0.55 (Table 1), a significant drop in precision. {FILLER}",
        "discussion": f"Latency rose by 3.48 ms but the difference was not statistically significant. {FILLER}",
        "conclusion": f"Fusion did not improve precision here. {FILLER}",
    }
    return ReportDraft(**{**base, **kw})


def rules(d: ReportDraft, ctx: dict[str, Any] = CTX) -> dict[str, Any]:
    return {e.rule.id: e for e in ENGINE.evaluate("report", d, rule_context(ctx))}


# ----------------------------------------------------------------------------- references


def test_references_are_rendered_from_metadata_in_citation_order() -> None:
    texts = ["See [P2] and [P1, P2].", "Also [P9]."]
    assert cited_keys(texts) == ["P2", "P1", "P9"]
    refs, numbers = build_references(texts, PAPERS)
    assert numbers == {"P2": 1, "P1": 2} and [r["key"] for r in refs] == ["P2", "P1"]
    assert number_citations("See [P1, P2] and [P9].", numbers) == "See [1, 2] and [P9?]."
    assert (
        refs[1]["text"]
        == "Kim, D., & Lee, S. (2023). Dense retrieval at scale. ACL. https://doi.org/10.1/abc"
    )
    assert (
        refs[0]["text"]
        == "Ruiz, A. (2024). Hybrid search for code docs. arXiv:2401.00001. https://arxiv.org/abs/2401.00001"
    )
    assert (
        render_reference(PAPERS["P3"])
        == "Anonymous (n.d.). Reciprocal rank fusion revisited. https://example.org/rrf"
    )
    many = format_authors([{"name": f"Author Number{i}"} for i in range(25)])
    assert many.count(",") > 19 and "…" in many and many.endswith("Number24, A.")


# ----------------------------------------------------------------------------- REP rules


def test_faithful_report_passes_every_rule() -> None:
    r = rules(draft())
    assert all(e.passed for e in r.values()), {k: v.explanation for k, v in r.items() if not v.passed}


def test_fabricated_citations_are_blocked() -> None:
    assert rules(draft(related_work=f"Prior work [P1, P7] shows gains. {FILLER}"))["REP-001"].blocking
    assert rules(draft(related_work=f"Smith et al. (2021) show gains [P1]. {FILLER}"))["REP-001"].blocking
    assert rules(draft(related_work=f"Gains were reported [3]. {FILLER}"))["REP-001"].blocking


def test_untraceable_numbers_are_blocked() -> None:
    r = rules(draft(results=f"Fusion reached a precision of 0.61 on 80 questions (Table 1). {FILLER}"))
    assert r["REP-002"].blocking
    assert [u["text"] for u in r["REP-002"].details["unmatched"]] == ["0.61", "80"]
    # numbers from the record are fine: paper years, seeds, budget, run seed, duration, percentages of means
    ok = rules(
        draft(
            methodology=f"Seeds 42 to 44, 10 minutes, seed 1234, 16 s, 55% precision, papers from 2023. {FILLER}"
        )
    )
    assert ok["REP-002"].passed, ok["REP-002"].explanation


def test_sections_significance_novelty_and_warnings() -> None:
    assert rules(draft(discussion="Too short."))["REP-003"].blocking
    assert rules(draft(discussion=f"Latency rose significantly. {FILLER}"))[
        "REP-004"
    ].blocking  # latency not significant
    assert rules(draft(introduction=f"This is the first study of fusion here. {FILLER}"))["REP-005"].blocking
    bounded = rules(draft(research_gap=f"No prior work was found in arXiv and OpenAlex [P2]. {FILLER}"))
    assert bounded["REP-005"].passed
    weak = rules(
        draft(related_work=f"One study exists [P1]. {FILLER}", research_gap=f"A gap remains [P1]. {FILLER}")
    )
    assert not weak["REP-006"].passed and not weak["REP-006"].blocking
    failed_analysis = {**CTX, "analysis": {**CTX["analysis"], "rules_passed": False}}
    assert not rules(draft(), failed_analysis)["REP-007"].passed


# ----------------------------------------------------------------------------- export


def _report(d: ReportDraft) -> dict[str, Any]:
    from app.agents.report import report_texts

    refs, _ = build_references(report_texts(d).values(), PAPERS)
    return {
        "content": d.model_dump(),
        "references_list": refs,
        "context": CTX,
        "version": 2,
        "status": "pending_approval",
        "created_at": None,
        "model": "fake",
        "project_title": "Hybrid retrieval",
    }


def test_export_is_deterministic_escaped_and_complete() -> None:
    d = draft(introduction=f"Markup like <script>alert(1)</script> is shown as text [P1]. {FILLER}")
    blocks = build_blocks(_report(d), with_figures=False)
    kinds = [b.kind for b in blocks]
    assert kinds.count("reference") == 2 and kinds.count("table") == 3
    html = render_html(blocks)
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "[1]" in html and "[P1]" not in html  # keys numbered
    assert render_html(build_blocks(_report(d), with_figures=False)) == html  # deterministic
    assert "Kim, D., &amp; Lee, S. (2023)" in html and "seed" in html.lower()

    full = build_blocks(_report(d))
    assert sum(b.kind == "figure" for b in full) == 2 and all(
        b.image and b.image[:4] == b"\x89PNG" for b in full if b.kind == "figure"
    )
    pdf = render_pdf(full)
    assert pdf.startswith(b"%PDF") and len(pdf) > 5000
    docx = render_docx(full)
    with zipfile.ZipFile(io.BytesIO(docx)) as z:
        xml = z.read("word/document.xml").decode()
        assert (
            "Ruiz, A. (2024)" in xml
            and "Appendix A" in xml
            and any(n.startswith("word/media/") for n in z.namelist())
        )


# ----------------------------------------------------------------------------- agent


class ScriptedLLM:
    model = "fake"

    def __init__(self, drafts: list[ReportDraft]) -> None:
        self.drafts, self.prompts = drafts, []  # type: ignore[var-annotated]

    async def parse(
        self, *, schema: Any, system: str, user: str, agent: str, purpose: str, meter: Any
    ) -> Any:
        self.prompts.append(user)
        await meter(CallRecord(agent, purpose, "fake", "fake", "h", 1, "ok"))
        return self.drafts[len(self.prompts) - 1]


async def test_agent_repairs_invented_citation_and_number() -> None:
    llm = ScriptedLLM([draft(related_work=f"Gains of 12% were shown [P8]. {FILLER}"), draft()])

    async def meter(_: CallRecord) -> None:
        return None

    res = await run_report_agent(
        llm=llm, rules=ENGINE, meter=meter, context=CTX, rule_context=rule_context(CTX)
    )  # type: ignore[arg-type]
    assert res.repairs == [["REP-001", "REP-002"]] and res.passed
    assert "P8" in llm.prompts[1] and "'12%'" in llm.prompts[1]
    assert "<papers" in llm.prompts[0] and '"P1"' in llm.prompts[0]


def test_live_run_findings_are_caught() -> None:
    """Problems found by reading the first live report (Phase 8)."""
    from app.analysis.numbers import unmatched_numbers
    from app.reports.context import strip_labels

    # internal evidence labels from older stored gap text are removed from the context ...
    assert strip_labels(
        "metrics (E21‑E24), yet RRF experiments (e.g., E14) report; see E3. Multilingual-E5 stays."
    ) == ("metrics, yet RRF experiments report; see the evidence. Multilingual-E5 stays.")
    # ... and rejected if the model writes them anyway
    assert rules(draft(research_gap=f"RAGVUE metrics (E21-E24) are unused [P2]. {FILLER}"))[
        "REP-001"
    ].blocking
    assert rules(draft(related_work=f"Multilingual-E5 and others were compared [P1, P2]. {FILLER}"))[
        "REP-001"
    ].passed
    # an unadjusted p-value presented as the adjusted one is rejected
    mislabelled = rules(draft(results=f"Precision fell (Holm-adjusted p = 0.00046) (Table 1). {FILLER}"))
    assert mislabelled["REP-002"].blocking and "adjusted p 0.00046" in mislabelled["REP-002"].explanation
    assert rules(draft(results=f"Precision fell (Holm-adjusted p = 0.0009) (Table 1). {FILLER}"))[
        "REP-002"
    ].passed
    # scientific notation: tiny p-values are not interchangeable; rounding at the written precision is
    tiny = {5.38848e-60, 1.61654e-59}
    assert unmatched_numbers({"t": "p = 1.6e-59 or 2e-59 or 5.4e-60"}, tiny, []) == []
    assert [m.text for m in unmatched_numbers({"t": "p = 3e-60"}, tiny, [])] == ["3e-60"]


def test_footer_states_the_review_status_truthfully() -> None:
    pending = render_html(build_blocks(_report(draft()), with_figures=False))
    assert "has not been approved at the final review" in pending and "approved this report" not in pending
    approved = render_html(build_blocks({**_report(draft()), "status": "approved"}, with_figures=False))
    assert "The researcher approved this report at the final review." in approved


def test_phase9_live_false_positives_are_gone() -> None:
    """Found in the Phase 9 live report: valid sentences that REP-001/REP-004 rejected."""
    interval = rules(draft(methodology=f"Min-max scaling maps each feature to [0,1] or [0.5, 1]. {FILLER}"))
    assert interval["REP-001"].passed, interval["REP-001"].explanation
    assert rules(draft(methodology=f"See [2, 3] for details. {FILLER}"))[
        "REP-001"
    ].blocking  # still a citation
    cited = rules(
        draft(
            related_work=f"Prior work found that hybrid retrieval significantly improves recall [P1, P2]. {FILLER}"
        )
    )
    assert cited["REP-004"].passed, cited["REP-004"].explanation  # the paper's finding; REP-008 checks it
    clause = rules(
        draft(
            results=f"Precision fell from 0.55 to 0.479 (Table 1); the adjusted p-value was 0.0009 (significant). {FILLER}"
        )
    )
    assert clause["REP-004"].passed, clause["REP-004"].explanation
    weak = rules(draft(research_gap=f"A gap remains in the literature. {FILLER}"))
    assert "(P2)" in weak["REP-006"].explanation  # keys keep their case in the message
