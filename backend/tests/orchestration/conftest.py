"""Workflow test harness: real Postgres + real LangGraph checkpointer + scripted fake LLM,
fake scholarly databases, a fake metadata verifier and generated PDFs (no network)."""

import copy
import hashlib
import math
import re
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from typing import Any

import pytest
from sqlalchemy import update

from app.agents.literature import PaperAnalysisDraft
from app.agents.synthesis import SynthesisDraft
from app.core.auth import AuthenticatedUser
from app.db import repositories as repo
from app.db.models import Job
from app.db.session import Database
from app.literature.fulltext import FetchError
from app.literature.sources import CandidatePaper, Verification
from app.llm.client import CallRecord, Meter
from app.orchestration import jobs
from app.orchestration.literature_stage import LiteratureConfig, LiteratureToolkit
from app.orchestration.runner import WorkflowRunner, checkpoint_dsn
from app.orchestration.service import StartOptions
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
    ) -> None:
        self.script = script
        self.prompts: list[str] = []  # planning prompts only
        self.calls: list[str] = []  # schema name of every call
        self.analysis_error = analysis_error

    async def parse(
        self, *, schema: Any, system: str, user: str, agent: str, purpose: str, meter: Meter
    ) -> Any:
        self.calls.append(schema.__name__)
        if schema is PaperAnalysisDraft:
            item: Any = self.analysis_error or fake_analysis(user)
        elif schema is SynthesisDraft:
            item = fake_synthesis(user)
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
    def __init__(self, name: str, papers: list[CandidatePaper], fail: bool = False) -> None:
        self.name = name
        self.papers = [p for p in papers if p.source == name]
        self.fail = fail
        self.queries: list[str] = []

    async def search(self, query: str, limit: int) -> list[CandidatePaper]:
        self.queries.append(query)
        if self.fail:
            from app.literature.sources import SourceError

            raise SourceError("HTTP 429")
        return [copy.deepcopy(p) for p in self.papers][:limit]


class FakeVerifier:
    async def verify(self, paper: CandidatePaper) -> Verification:
        if paper.doi or paper.arxiv_id:
            return Verification(True, "crossref" if paper.doi else "arxiv", paper.title, 1.0)
        return Verification(False, "none", detail="no DOI or arXiv id to verify")


def fake_toolkit(
    *, failing_sources: Sequence[str] = (), papers: list[CandidatePaper] | None = None
) -> LiteratureToolkit:
    pool = papers if papers is not None else fake_papers()
    pdf = make_pdf(PAPER_TEXT)

    async def fetch(url: str) -> bytes:
        if "arxiv.org" in url:
            return pdf
        raise FetchError("HTTP 403")

    return LiteratureToolkit(
        sources=[
            FakeSource(n, pool, n in failing_sources) for n in ("arxiv", "semantic_scholar", "openalex")
        ],
        verifier=FakeVerifier(),
        fetch_pdf=fetch,
        embedder_factory=HashEmbedder,
        config=LiteratureConfig(results_per_query=10, max_queries=3, max_papers=4, min_relevance=0.0),
        llm_retry_waits=(0.0,),
    )


@pytest.fixture
def make_runner(database: Database, database_url: str) -> Callable[[Any], Any]:
    def factory(llm: Any, literature: LiteratureToolkit | None = None) -> Any:
        return WorkflowRunner.open(
            database,
            checkpoint_dsn(database_url),
            llm=llm,
            rules=default_engine(),
            literature=literature or fake_toolkit(),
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
