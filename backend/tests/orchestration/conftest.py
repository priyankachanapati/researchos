"""Workflow test harness: real Postgres + real LangGraph checkpointer + scripted fake LLM,
fake scholarly databases, a fake metadata verifier and generated PDFs (no network)."""

import copy
import hashlib
import json
import math
import re
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from typing import Any

import pytest
from sqlalchemy import update

from app.agents.analysis import ResultsAnalysisDraft
from app.agents.attribution import AttributionJudgement
from app.agents.coding import CodeDraft
from app.agents.design import ExperimentDesign
from app.agents.gaps import AddressingJudgement, GapSetDraft
from app.agents.literature import PaperAnalysisDraft
from app.agents.report import ReportDraft
from app.agents.synthesis import SynthesisDraft
from app.core.auth import AuthenticatedUser
from app.db import repositories as repo
from app.db.models import Job
from app.db.session import Database
from app.literature.fulltext import FetchError
from app.literature.sources import CandidatePaper, Verification
from app.llm.client import CallRecord, Meter
from app.orchestration import jobs
from app.orchestration.experiment_stage import ExperimentToolkit
from app.orchestration.literature_stage import LiteratureConfig, LiteratureToolkit
from app.orchestration.runner import WorkflowRunner, checkpoint_dsn
from app.orchestration.service import StartOptions
from app.sandbox.runner import ExecutionRequest, ExecutionResult
from app.symbolic.engine import default_engine

from ..conftest import new_user_id

OPTS = StartOptions(agent_model="fake-model", llm_configured=True)


def valid_plan(
    domain: str = "ai_ml", question: str = "Does hybrid retrieval improve RAG answer faithfulness?"
) -> dict[str, Any]:
    stages = (
        ["literature", "synthesis", "gaps", "experiment_design", "coding", "results", "report"]
        if domain == "ai_ml"
        else ["literature", "synthesis", "gaps", "report"]
    )
    resources = (
        [
            {"type": "dataset", "name": "BEIR", "purpose": "evaluation"},
            {"type": "library", "name": "rank_bm25", "purpose": "BM25"},
        ]
        if domain == "ai_ml"
        else [{"type": "literature_source", "name": "Semantic Scholar", "purpose": "search"}]
    )
    return {
        "title": "Hybrid retrieval for RAG faithfulness",
        "research_question": question,
        "summary": "Compare dense and hybrid retrieval for answer faithfulness.",
        "objectives": [
            {
                "id": "O1",
                "statement": "Review hybrid retrieval literature",
                "success_criteria": ["10+ relevant papers"],
            },
            {
                "id": "O2",
                "statement": "Measure faithfulness",
                "success_criteria": ["faithfulness delta with CI"],
            },
        ],
        "sub_questions": [
            {"id": "Q1", "question": "How is faithfulness measured?", "objective_ids": ["O1", "O2"]}
        ],
        "stages": [
            {
                "stage": st,
                "goal": f"{st} goal",
                "tasks": ["task"],
                "outputs": ["output"],
                "objective_ids": ["O1", "O2"],
            }
            for st in stages
        ],
        "search_queries": ["hybrid retrieval RAG", "BM25 dense fusion", "RAG faithfulness evaluation"],
        "scope": {"in_scope": ["English text"], "out_of_scope": ["multimodal"]},
        "resources": resources,
        "expected_outcomes": ["Evidence on whether hybrid retrieval helps"],
        "risks": [{"risk": "Small effect", "mitigation": "Use enough queries"}],
        "assumptions": ["CPU-scale experiments suffice"],
    }


def broken_plan() -> dict[str, Any]:
    p = valid_plan()
    p["stages"] = p["stages"][:3]  # PLAN-003: missing stages
    return p


class FakeLLM:
    """Scripted model. Plans come from `script` (in order); paper analyses and syntheses are
    derived from the prompt so their quotes and evidence labels are realistic. Meters every
    call like the real client."""

    model = "fake-model"

    def __init__(
        self,
        script: list[dict[str, Any] | Exception] | Callable[[int], dict[str, Any]],
        *,
        analysis_error: Exception | None = None,
        judge_error: Exception | None = None,
        code_script: list[str] | None = None,
        design: dict[str, Any] | None = None,
        results_script: list[dict[str, Any] | None] | None = None,
        report_script: list[dict[str, Any] | None] | None = None,
        attribution: str = "supported",  # verdict for every cited sentence, or "error"
    ) -> None:
        self.script = script
        self.prompts: list[str] = []  # planning prompts only
        self.calls: list[str] = []  # schema name of every call
        self.analysis_error = analysis_error
        self.judge_error = judge_error
        self.code_script = code_script if code_script is not None else ["bad_import", "good"]
        self.design = design
        self.code_calls = 0
        self.code_prompts: list[str] = []
        self.results_script = results_script or []
        self.results_calls = 0
        self.report_script = report_script or []
        self.report_calls = 0
        self.report_prompts: list[str] = []
        self.attribution = attribution

    async def parse(
        self, *, schema: Any, system: str, user: str, agent: str, purpose: str, meter: Meter
    ) -> Any:
        self.calls.append(schema.__name__)
        if schema is PaperAnalysisDraft:
            item: Any = self.analysis_error or fake_analysis(user)
        elif schema is SynthesisDraft:
            item = fake_synthesis(user)
        elif schema is GapSetDraft:
            item = fake_gaps(user)
        elif schema is AddressingJudgement:
            item = self.judge_error or fake_judgement(user)
        elif schema is ExperimentDesign:
            item = self.design or fake_design()
        elif schema is ResultsAnalysisDraft:
            self.results_calls += 1
            scripted = (
                self.results_script[self.results_calls - 1]
                if self.results_calls <= len(self.results_script)
                else None
            )
            item = scripted if scripted is not None else fake_results_analysis(user)
        elif schema is ReportDraft:
            self.report_calls += 1
            self.report_prompts.append(user)
            scripted_report = (
                self.report_script[self.report_calls - 1]
                if self.report_calls <= len(self.report_script)
                else None
            )
            item = scripted_report if scripted_report is not None else fake_report(user)
        elif schema is AttributionJudgement:
            if self.attribution == "error":
                item = RuntimeError("judge unavailable")
            else:
                n = len(re.findall(r"^\d+\. \[", user.split("<sentences>")[1], re.M))
                item = {
                    "verdicts": [
                        {"index": i, "verdict": self.attribution, "reason": "fake"} for i in range(n)
                    ]
                }
        elif schema is CodeDraft:
            self.code_calls += 1
            self.code_prompts.append(user)
            kind = self.code_script[min(self.code_calls, len(self.code_script)) - 1]
            item = fake_code(kind, user)
        else:
            self.prompts.append(user)
            n = len(self.prompts)
            item = self.script(n) if callable(self.script) else self.script[min(n, len(self.script)) - 1]
        if isinstance(item, Exception):
            await meter(CallRecord(agent, purpose, "fake", self.model, "h", 5, "error", error=str(item)))
            raise item
        await meter(
            CallRecord(agent, purpose, "fake", self.model, "h", 12, "ok", input_tokens=900, output_tokens=450)
        )
        return schema.model_validate(copy.deepcopy(item))


PASSAGE = re.compile(r'<passage label="(P\d+)"[^>]*>\n(.*?)\n</passage>', re.S)
SENTENCE = re.compile(r"[^.!?]{40,}[.!?]")


def fake_analysis(prompt: str) -> dict[str, Any]:
    passages = PASSAGE.findall(prompt)
    findings, limitations = [], []
    for label, text in passages:
        for sent in SENTENCE.findall(text):
            sent = sent.strip()
            if "limitation" in sent.lower() and not limitations:
                limitations.append(
                    {
                        "statement": "Small evaluation set.",
                        "quote": sent,
                        "passage": label,
                        "stated_by_authors": True,
                    }
                )
            elif len(findings) < 2 and "limitation" not in sent.lower():
                findings.append({"statement": "Reported result.", "quote": sent, "passage": label})
    if "Paraphrased" in prompt:  # a paper whose quote the model "paraphrases"
        findings.append(
            {
                "statement": "Paraphrase.",
                "quote": "hybrid retrieval is universally superior to all",
                "passage": "P1",
            }
        )
    return {
        "methodology": "The authors compare retrieval pipelines on a benchmark.",
        "findings": findings,
        "limitations": limitations,
        "conclusions": "Hybrid retrieval helps.",
        "relevance": "Directly addresses the research question.",
    }


EVIDENCE = re.compile(r'<evidence id="(E\d+)" paper="([^"]+)"')


def fake_synthesis(prompt: str) -> dict[str, Any]:
    items = EVIDENCE.findall(prompt)
    first_label, first_paper = items[0]
    other = next((lab for lab, paper in items if paper != first_paper), None)
    claims = [
        # valid consensus when a second paper exists
        {
            "text": "Hybrid retrieval improves faithfulness.",
            "claim_type": "consensus",
            "sub_question_ids": ["Q1"],
            "evidence": [{"id": first_label, "stance": "supports"}]
            + ([{"id": other, "stance": "supports"}] if other else []),
        },
        # consensus backed by one paper only -> reclassified to finding
        {
            "text": "One paper reports gains on small sets.",
            "claim_type": "consensus",
            "sub_question_ids": ["Q1"],
            "evidence": [{"id": first_label, "stance": "supports"}],
        },
        # cites a label that does not exist -> claim removed
        {
            "text": "An invented claim.",
            "claim_type": "finding",
            "sub_question_ids": [],
            "evidence": [{"id": "E999", "stance": "supports"}],
        },
    ]
    return {
        "overview": "The literature broadly supports hybrid retrieval.",
        "themes": [{"title": "Fusion", "summary": "RRF is common."}],
        "claims": claims,
        "open_questions": ["How large is the effect on code documentation?"],
    }


GAP_EVIDENCE = re.compile(
    r'<evidence id="(E\d+)" paper="([^"]+)" kind="([a-z_]+)"( stated_by_authors="true")?'
)


def fake_gaps(prompt: str) -> dict[str, Any]:
    items = GAP_EVIDENCE.findall(prompt)
    stated = next((lab for lab, _p, _k, flag in items if flag), items[0][0])
    first_paper = items[0][1]
    other = next((lab for lab, paper, _k, _f in items if paper != first_paper), None)
    revised = "<researcher_feedback>" in prompt
    return {
        "summary": "Evaluation of fusion on API documentation is thin. This is a novel area.",
        "gaps": [
            {
                "title": "Fusion on small API corpora" + (" (revised)" if revised else ""),
                "description": "Evaluations use small, single-framework sets.",
                "rationale": "Authors say so.",
                "proposed_type": "author_reported",
                "sub_question_ids": ["Q1"],
                "supporting": [stated],
                "counter": [],
                "search_queries": ["gap: fusion small corpora"],
            },
            {
                "title": "Latency cost of fusion",
                "description": "Latency of RRF on large corpora is unmeasured.",
                "rationale": "Two papers note it.",
                "proposed_type": "candidate",
                "sub_question_ids": ["Q1"],
                "supporting": [items[0][0]] + ([other] if other else []),
                "counter": [],
                "search_queries": ["gap: fusion latency"],
            },
            {
                "title": "A novel faithfulness metric",
                "description": "No one measures claim-level faithfulness. "
                "This has never been studied before.",
                "rationale": "Inferred from the evidence.",
                "proposed_type": "inferred",
                "sub_question_ids": [],
                "supporting": [items[-1][0]],
                "counter": [],
                "search_queries": ["gap: claim faithfulness metric"],
            },
            {
                "title": "Invented gap",
                "description": "Cites nothing real.",
                "rationale": "None.",
                "proposed_type": "candidate",
                "sub_question_ids": [],
                "supporting": ["E999"],
                "counter": [],
                "search_queries": [],
            },
        ],
    }


def fake_judgement(prompt: str) -> dict[str, Any]:
    results = re.findall(r'<result number="(\d+)"[^>]*>([^<]*)</result>', prompt)

    def relation(text: str) -> str:
        if text.startswith("Addressing"):
            return "addresses"
        return "partially" if text.startswith("Partly") else "unrelated"

    return {
        "results": [{"index": int(n), "relation": relation(text), "reason": "fake"} for n, text in results]
    }


def fake_results_analysis(prompt: str) -> dict[str, Any]:
    """A faithful analysis built from the statistics in the prompt (numbers copied, verdicts derived)."""
    stats = json.loads(re.search(r"<statistics>\n(.*?)\n</statistics>", prompt, re.S).group(1))  # type: ignore[union-attr]
    mapping = json.loads(
        re.search(r"<hypothesis_comparisons>\n(.*?)\n</hypothesis_comparisons>", prompt, re.S).group(1)  # type: ignore[union-attr]
    )
    comps = {c["id"]: c for c in stats["comparisons"]}
    findings = []
    for hyp, ids in mapping.items():
        for cid in ids:
            c = comps[cid]
            if c["significant"]:
                verdict = "supported" if c["direction"] == "higher" else "not_supported"
            else:
                verdict = "inconclusive"
            findings.append(
                {
                    "hypothesis_id": hyp,
                    "comparison_id": cid,
                    "expected_direction": "increase",
                    "verdict": verdict,
                    "interpretation": f"The treatment mean was {c['treatment_mean']:.3f} against "
                    f"{c['control_mean']:.3f} for the control.",
                }
            )
    return {
        "summary": f"The experiment compared {len(stats['comparisons'])} metric(s).",
        "findings": findings,
        "unexpected_outcomes": [],
        "limitations": ["The number of evaluated units is small."],
        "conclusions": ["The results are reported as measured."],
    }


def fake_report(prompt: str) -> dict[str, Any]:
    """A faithful report built from the prompt's context: real paper keys, real statistics."""
    papers = json.loads(re.search(r"<papers[^>]*>\n(.*?)\n</papers>", prompt, re.S).group(1))  # type: ignore[union-attr]
    gap = json.loads(re.search(r"<selected_gap>\n(.*?)\n</selected_gap>", prompt, re.S).group(1))  # type: ignore[union-attr]
    stats = json.loads(re.search(r"<statistics>\n(.*?)\n</statistics>", prompt, re.S).group(1))  # type: ignore[union-attr]
    keys = [p["key"] for p in papers]
    gap_keys = sorted({e["paper"] for e in (gap or {}).get("evidence", [])}) or keys[:1]
    c = stats["comparisons"][0]
    filler = (
        "The study follows the approved plan and reports only what the stored research record supports, "
        "with each statement traceable to the reviewed literature or to the computed statistics of the run."
    )
    return {
        "title": "Fusion versus dense retrieval: a controlled comparison",
        "abstract": f"This report compares {c['treatment']} with {c['control']}. {filler} {filler} {filler}",
        "introduction": f"The research question asks whether fusion improves retrieval. {filler} {filler}",
        "related_work": f"Prior studies report gains from hybrid retrieval [{', '.join(keys[:2])}]. {filler} {filler}",
        "research_gap": f"The selected gap is supported by the reviewed evidence [{', '.join(gap_keys)}]. {filler} {filler}",
        "methodology": f"Both conditions were evaluated with the same data and seeds. {filler} {filler}",
        "results": f"The treatment mean was {c['treatment_mean']:.3f} against {c['control_mean']:.3f} (Table 1). {filler} {filler}",
        "discussion": f"The difference should be read with the limitations of the analysis in mind. {filler} {filler}",
        "conclusion": f"The evidence supports only the conclusions stated in the analysis. {filler} {filler}",
    }


def fake_design(**overrides: Any) -> dict[str, Any]:
    design = {
        "title": "Fusion vs dense retrieval on bundled data",
        "objective": "Test whether fusion improves retrieval quality.",
        "hypotheses": [
            {
                "id": "H1",
                "h0": "No difference",
                "h1": "Fusion is better",
                "independent_variable": "retriever",
                "dependent_variable": "quality",
            }
        ],
        "independent_variables": [{"name": "retriever", "description": "method", "levels": ["dense", "rrf"]}],
        "dependent_variables": [{"name": "quality", "metric": "accuracy"}],
        "control": {"name": "dense_only", "description": "dense baseline"},
        "treatments": [{"name": "rrf", "description": "fusion"}],
        "baselines": ["dense retrieval"],
        "datasets": [{"dataset_id": "sklearn-bundled", "usage": "iris"}],
        "metrics": [
            {"name": "accuracy", "definition": "share of correct predictions", "higher_is_better": True}
        ],
        "methodology": ["load data", "run both conditions", "compare"],
        "statistical_test": "paired t-test, alpha 0.05",
        "budget": {"max_minutes": 5, "seeds": [1, 2, 3]},
        "threats_to_validity": ["small data"],
        "limitations_vs_gap": "Proxy metric only.",
    }
    design.update(overrides)
    return design


GOOD_RESULTS = (
    '{"conditions": [{"name": "dense_only", "seed": 1, "metrics": {"accuracy": 0.81}}, '
    '{"name": "rrf", "seed": 1, "metrics": {"accuracy": 0.86}}]}'
)


def fake_code(kind: str, prompt: str) -> dict[str, Any]:
    body = {
        "good": "",
        "bad_import": "import requests\n",
        "crash": "raise SystemExit(3)  # FAKE_CRASH\n",
        "timeout": "# FAKE_TIMEOUT\n",
        "bad_results": "# FAKE_BAD_RESULTS\n",
    }[kind]
    code = (
        "import json\nimport os\nimport random\n\nimport numpy as np\n"
        + body
        + "random.seed(1)\nnp.random.seed(1)\nSMOKE = os.environ.get('SMOKE') == '1'\n"
        + f"# RESULTS: {GOOD_RESULTS}\n"
        + "with open('results.json', 'w') as f:\n    json.dump({}, f)\n"
    )
    kb = re.search(r'<passage label="(K\d+)"[^>]*>\n(.{20,80}?)[.\n]', prompt, re.S)
    citations = [{"used_for": "API usage", "passage": kb.group(1), "quote": kb.group(2)}] if kb else []
    return {
        "files": [{"path": "main.py", "content": code}],
        "entrypoint": "main.py",
        "notes": f"fake code ({kind})",
        "kb_citations": citations,
    }


class FakeRunner:
    """Stands in for E2B: never executes code; derives the outcome from markers in it."""

    provider = "fake"

    def __init__(self, error: str | None = None, fail_full: bool = False) -> None:
        self.requests: list[ExecutionRequest] = []
        self.error = error
        self.fail_full = fail_full

    async def run(self, request: ExecutionRequest) -> ExecutionResult:
        self.requests.append(request)
        code = request.files.get(request.entrypoint, "")
        if self.error:
            return ExecutionResult(None, "", "", None, False, 5, None, self.provider, error=self.error)
        if "FAKE_TIMEOUT" in code:
            return ExecutionResult(
                None, "", f"Timed out after {request.timeout_s} s", None, True, 10, "sbx", "fake"
            )
        if "FAKE_CRASH" in code or (self.fail_full and not request.smoke):
            return ExecutionResult(3, "", "Traceback ...\nValueError: boom", None, False, 10, "sbx", "fake")
        if "FAKE_BAD_RESULTS" in code:
            return ExecutionResult(0, "done", "", '{"conditions": []}', False, 10, "sbx", "fake")
        m = re.search(r"# RESULTS: (\{.*\})", code)
        return ExecutionResult(0, "done\n", "", m.group(1) if m else None, False, 12, "sbx-fake", "fake")


def fake_experiments(tmp: Any = None, **kw: Any) -> ExperimentToolkit:
    import tempfile
    from pathlib import Path

    return ExperimentToolkit(
        runner=kw.pop("runner", FakeRunner()),
        embedder_factory=HashEmbedder,
        dataset_cache=Path(tmp or tempfile.mkdtemp()),
        **{"max_minutes": 10, "smoke_timeout_s": 60, "max_attempts": 3, "require_code_approval": True, **kw},
    )


class HashEmbedder:
    WORD = re.compile(r"[a-z0-9]+")

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * 384
        for w in self.WORD.findall(text.lower()):
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 384] += 1.0  # noqa: S324 - not security
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


def make_pdf(paragraphs: list[str]) -> bytes:
    import pymupdf

    doc = pymupdf.open()  # type: ignore[no-untyped-call]
    page = doc.new_page()
    y = 72.0
    for para in paragraphs:
        rect = pymupdf.Rect(72, y, 540, y + 120)
        page.insert_textbox(rect, para, fontsize=10)
        y += 130
        if y > 700:
            page = doc.new_page()
            y = 72.0
    data: bytes = doc.tobytes()
    doc.close()
    return data


PAPER_TEXT = [
    "1 Introduction",
    "We study retrieval augmented generation for technical documentation and compare dense, sparse and "
    "fused retrieval pipelines on a shared benchmark of developer questions.",
    "3 Results",
    "Hybrid retrieval with reciprocal rank fusion improved answer faithfulness by twelve points over dense "
    "retrieval alone on our benchmark of developer questions.",
    "5 Limitations",
    "A limitation of our study is the small evaluation set of two hundred questions from a single framework.",
    "References",
    "[1] Cormack et al. Reciprocal rank fusion outperforms Condorcet. SIGIR 2009.",
]


def fake_papers() -> list[CandidatePaper]:
    def paper(i: int, title: str, source: str, **kw: Any) -> CandidatePaper:
        return CandidatePaper(
            title=title,
            source=source,
            query="hybrid retrieval RAG",
            authors=[f"Author{i} Smith", "B. Jones", "C. Lee"],
            year=2020 + i,
            venue="ACL",
            abstract=f"We evaluate hybrid retrieval for RAG answer faithfulness in study {i}. "
            "Fusion of BM25 and dense retrieval is compared with dense retrieval alone.",
            **kw,
        )

    return [
        paper(
            1,
            "Hybrid retrieval for faithful RAG",
            "arxiv",
            arxiv_id="2401.00001",
            pdf_url="https://arxiv.org/pdf/2401.00001",
            open_access=True,
        ),
        paper(
            2,
            "Reciprocal rank fusion in RAG pipelines",
            "openalex",
            doi="10.1000/rrf.2",
            pdf_url="https://example.org/rrf.pdf",
            open_access=True,
        ),
        paper(3, "Dense retrieval faithfulness study Paraphrased", "semantic_scholar", doi="10.1000/dense.3"),
        paper(4, "Fabricated survey of RAG faithfulness", "semantic_scholar"),  # no DOI/arXiv: unverifiable
        paper(5, "Evaluating RAG faithfulness metrics", "openalex", doi="10.1000/eval.5"),
    ]


class FakeSource:
    def __init__(
        self,
        name: str,
        papers: list[CandidatePaper],
        fail: bool = False,
        addressing: bool = False,
        partial: bool = False,
    ) -> None:
        self.name = name
        self.papers = [p for p in papers if p.source == name]
        self.fail = fail
        self.addressing = addressing
        self.partial = partial
        self.queries: list[str] = []

    async def search(self, query: str, limit: int) -> list[CandidatePaper]:
        self.queries.append(query)
        if self.fail:
            from app.literature.sources import SourceError

            raise SourceError("HTTP 429")
        if query.startswith("gap:"):  # targeted gap searches
            if self.partial and "latency" in query and self.name == "openalex":
                return [
                    CandidatePaper(
                        "Partly related study of fusion latency in web search",
                        self.name,
                        query,
                        year=2025,
                        abstract="Latency of rank fusion in web search engines.",
                        doi="10.1000/web.7",
                    )
                ]
            if self.addressing and "latency" in query and self.name == "openalex":
                return [
                    CandidatePaper(
                        "Addressing work on fusion latency at scale",
                        self.name,
                        query,
                        year=2026,
                        abstract="We measure RRF latency on large corpora.",
                        doi="10.1000/lat.9",
                    )
                ]
            return [copy.deepcopy(p) for p in self.papers][:limit]  # already in the review: excluded
        return [copy.deepcopy(p) for p in self.papers][:limit]


class FakeVerifier:
    async def verify(self, paper: CandidatePaper) -> Verification:
        if paper.doi or paper.arxiv_id:
            return Verification(True, "crossref" if paper.doi else "arxiv", paper.title, 1.0)
        return Verification(False, "none", detail="no DOI or arXiv id to verify")


def fake_toolkit(
    *,
    failing_sources: Sequence[str] = (),
    papers: list[CandidatePaper] | None = None,
    addressing: bool = False,
    partial: bool = False,
) -> LiteratureToolkit:
    pool = papers if papers is not None else fake_papers()
    pdf = make_pdf(PAPER_TEXT)

    async def fetch(url: str) -> bytes:
        if "arxiv.org" in url:
            return pdf
        raise FetchError("HTTP 403")

    return LiteratureToolkit(
        sources=[
            FakeSource(n, pool, n in failing_sources, addressing, partial)
            for n in ("arxiv", "semantic_scholar", "openalex")
        ],
        verifier=FakeVerifier(),
        fetch_pdf=fetch,
        embedder_factory=HashEmbedder,
        config=LiteratureConfig(results_per_query=10, max_queries=3, max_papers=4, min_relevance=0.0),
        llm_retry_waits=(0.0,),
    )


@pytest.fixture
def make_runner(database: Database, database_url: str) -> Callable[[Any], Any]:
    def factory(
        llm: Any,
        literature: LiteratureToolkit | None = None,
        experiments: Any = None,
        *,
        max_plan_changes: int = 0,  # the 4-paper fixture always trips CTL-QUAL-001; controller tests opt in
        token_budget: int | None = None,
    ) -> Any:
        return WorkflowRunner.open(
            database,
            checkpoint_dsn(database_url),
            llm=llm,
            rules=default_engine(),
            literature=literature or fake_toolkit(),
            experiments=experiments or fake_experiments(),
            max_plan_changes=max_plan_changes,
            token_budget=token_budget,
        )

    return factory


async def drain(runner: WorkflowRunner, run_id: uuid.UUID, *, max_jobs: int = 10) -> int:
    """Process all ready jobs of one run (making delayed retries ready immediately)."""
    processed = 0
    for _ in range(max_jobs):
        async with runner.db.system_transaction() as s:
            await s.execute(
                update(Job).where(Job.run_id == run_id, Job.status == "queued").values(run_after=jobs_now())
            )
        job = await jobs.claim(runner.db, "test-worker", run_id=run_id)
        if job is None:
            return processed
        await runner.handle(job, "test-worker")
        processed += 1
    raise AssertionError("too many jobs")


def jobs_now() -> Any:
    from sqlalchemy import func

    return func.now()


async def make_user_project(
    db: Database,
    *,
    domain: str = "ai_ml",
    question: str | None = "Does hybrid retrieval improve RAG answer faithfulness?",
) -> tuple[AuthenticatedUser, uuid.UUID]:
    uid = new_user_id()
    user = AuthenticatedUser(user_id=uid, role="researcher", email=f"{uid}@example.test")
    async with db.user_transaction(user) as s:
        await repo.ensure_profile(s, user)
        project, _ = await repo.create_project(
            s, title="Hybrid RAG study", description="Context", domain=domain, research_question=question
        )
    return user, project.id


@pytest.fixture
async def user_project(database: Database) -> AsyncIterator[tuple[AuthenticatedUser, uuid.UUID]]:
    yield await make_user_project(database)


async def select_first_gap(db: Database, user: AuthenticatedUser, run_id: uuid.UUID) -> uuid.UUID:
    """Approve the pending gap gate of a run by choosing its first gap; returns the gap id."""
    from sqlalchemy import select

    from app.db.models import Approval, ApprovalStatus, ResearchGap
    from app.orchestration.service import decide

    async with db.user_transaction(user) as s:
        approval = await s.scalar(
            select(Approval).where(
                Approval.run_id == run_id, Approval.gate == "gap", Approval.status == ApprovalStatus.pending
            )
        )
        assert approval is not None, "no pending gap selection"
        gap_id = await s.scalar(
            select(ResearchGap.id)
            .where(ResearchGap.gap_set_id == approval.target_id)
            .order_by(ResearchGap.position)
        )
    assert gap_id is not None
    await decide(
        db,
        user,
        default_engine(),
        approval.id,
        decision="approve",
        feedback=None,
        edited_plan=None,
        selected_gap_id=gap_id,
    )
    return gap_id


async def approve_gate(
    db: Database, user: AuthenticatedUser, run_id: uuid.UUID, gate: str, **kw: Any
) -> uuid.UUID:
    """Approve the pending approval of `gate` for a run; returns the approval's target id."""
    from sqlalchemy import select

    from app.db.models import Approval, ApprovalStatus
    from app.orchestration.service import decide

    async with db.user_transaction(user) as s:
        approval = await s.scalar(
            select(Approval).where(
                Approval.run_id == run_id, Approval.gate == gate, Approval.status == ApprovalStatus.pending
            )
        )
    assert approval is not None, f"no pending {gate} approval"
    await decide(
        db,
        user,
        default_engine(),
        approval.id,
        decision=kw.pop("decision", "approve"),
        feedback=kw.pop("feedback", None),
        edited_plan=None,
        **kw,
    )
    return approval.target_id


async def finish_experiment(
    db: Database, user: AuthenticatedUser, runner: Any, run_id: uuid.UUID, *, approve_report: bool = True
) -> None:
    """From a pending design gate: approve the design, then the code, run it, analyse the results,
    write the report and (by default) approve it at the final review."""
    await approve_gate(db, user, run_id, "design")
    await drain(runner, run_id)
    await approve_gate(db, user, run_id, "code")
    await drain(runner, run_id)
    if approve_report and await has_pending(db, user, run_id, "report"):  # a failed run has no report
        await approve_gate(db, user, run_id, "report")
        await drain(runner, run_id)


async def has_pending(db: Database, user: AuthenticatedUser, run_id: uuid.UUID, gate: str) -> bool:
    from sqlalchemy import select

    from app.db.models import Approval, ApprovalStatus

    async with db.user_transaction(user) as s:
        found = await s.scalar(
            select(Approval.id).where(
                Approval.run_id == run_id, Approval.gate == gate, Approval.status == ApprovalStatus.pending
            )
        )
    return found is not None
