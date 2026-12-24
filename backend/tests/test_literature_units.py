"""Phase 4 units without a database: scholarly clients (mocked HTTP), metadata verification,
safe PDF download, PDF extraction, quote location, synthesis rules and fixes."""

import json
from typing import Any

import httpx
import pytest

from app.agents.literature import PaperAnalysisDraft, PassageRef, check_quotes, locate
from app.agents.synthesis import SynthesisDraft, apply_deterministic_fixes
from app.literature import fulltext
from app.literature.sources import (
    ArxivSource,
    CandidatePaper,
    MetadataVerifier,
    OpenAlexSource,
    SemanticScholarSource,
    SourceError,
    merge_candidates,
    normalize_arxiv,
    normalize_doi,
    title_similarity,
)
from app.symbolic.engine import default_engine

from .orchestration.conftest import PAPER_TEXT, make_pdf

ARXIV_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/2401.12345v2</id>
    <published>2024-01-22T00:00:00Z</published>
    <title>Hybrid   Retrieval for
      RAG</title>
    <summary>We study hybrid retrieval.</summary>
    <author><name>Ada Lovelace</name></author>
    <author><name>Alan Turing</name></author>
    <arxiv:doi>10.1000/XYZ.1</arxiv:doi>
  </entry>
  <entry><id>http://arxiv.org/abs/bad</id><title>No valid id</title></entry>
</feed>"""


def _client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# ----------------------------------------------------------------------------- normalisation


def test_identifier_normalisation() -> None:
    assert normalize_doi("https://doi.org/10.1145/ABC.123") == "10.1145/abc.123"
    assert normalize_doi("doi:10.1000/x") == "10.1000/x"
    assert normalize_doi("not a doi") is None
    assert normalize_arxiv("https://arxiv.org/abs/2401.12345v3") == "2401.12345"
    assert normalize_arxiv("arXiv:2401.12345") == "2401.12345"
    assert normalize_arxiv("https://arxiv.org/pdf/2401.12345v1.pdf") == "2401.12345"
    assert normalize_arxiv("hep-th/9901001") == "hep-th/9901001"
    assert normalize_arxiv("garbage") is None
    assert title_similarity("Attention Is All You Need", "attention is all you need.") == 1.0
    assert title_similarity("Attention is all you need", "BERT: pre-training") < 0.5


def test_merge_deduplicates_by_doi_arxiv_and_title() -> None:
    a = CandidatePaper("Hybrid Retrieval", "arxiv", "q1", arxiv_id="2401.1", abstract="short")
    b = CandidatePaper(
        "Hybrid retrieval",
        "openalex",
        "q2",
        doi="10.1/x",
        arxiv_id="2401.1",
        abstract="a much longer abstract",
        citation_count=5,
    )
    c = CandidatePaper("hybrid retrieval!", "semantic_scholar", "q3")
    d = CandidatePaper("Something else", "arxiv", "q1")
    merged = merge_candidates([a, b, c, d])
    assert len(merged) == 2
    m = merged[0]
    assert m.doi == "10.1/x" and m.citation_count == 5 and m.abstract == "a much longer abstract"
    assert {f["source"] for f in m.found_by} == {"arxiv", "openalex", "semantic_scholar"}


# ----------------------------------------------------------------------------- clients


async def test_arxiv_parsing_and_lookup() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, text=ARXIV_FEED)

    async with _client(handler) as c:
        src = ArxivSource(c, interval_s=0)
        found = await src.search("hybrid retrieval RAG", 5)
        assert len(found) == 1
        p = found[0]
        assert p.arxiv_id == "2401.12345" and p.doi == "10.1000/xyz.1" and p.year == 2024
        assert p.title == "Hybrid Retrieval for RAG" and p.authors == ["Ada Lovelace", "Alan Turing"]
        assert p.pdf_url == "https://arxiv.org/pdf/2401.12345" and p.open_access
        assert "all:hybrid AND all:retrieval AND all:RAG" in str(seen[0].url).replace("%3A", ":").replace(
            "+", " "
        )
        assert (await src.lookup("2401.12345")) is not None


async def test_semantic_scholar_parsing_and_retry_then_error() -> None:
    calls = {"n": 0}
    body = {
        "data": [
            {
                "paperId": "abc",
                "title": "RRF study",
                "year": 2021,
                "venue": "SIGIR",
                "authors": [{"name": "G. Cormack"}],
                "externalIds": {"DOI": "10.1145/RRF", "ArXiv": "2101.00001"},
                "citationCount": 42,
                "openAccessPdf": {"url": "https://x.org/a.pdf", "license": "CCBY"},
                "abstract": "<p>Fusion</p> works.",
            }
        ]
    }

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        assert req.headers.get("x-api-key") == "k"
        return httpx.Response(429) if calls["n"] == 1 else httpx.Response(200, json=body)

    async with _client(handler) as c:
        src = SemanticScholarSource(c, api_key="k", interval_s=0)
        import app.literature.sources as mod

        orig = mod.asyncio.sleep

        async def no_sleep(_: float) -> None:
            return None

        mod.asyncio.sleep = no_sleep  # type: ignore[assignment]
        try:
            [p] = await src.search("rrf", 3)
        finally:
            mod.asyncio.sleep = orig  # type: ignore[assignment]
    assert calls["n"] == 2
    assert p.doi == "10.1145/rrf" and p.arxiv_id == "2101.00001" and p.citation_count == 42
    assert (
        p.pdf_url == "https://arxiv.org/pdf/2101.00001"
        and p.license == "CCBY"
        and p.abstract == "Fusion works."
    )

    async with _client(lambda r: httpx.Response(503)) as c:
        src = SemanticScholarSource(c, interval_s=0)
        mod.asyncio.sleep = no_sleep  # type: ignore[assignment]
        try:
            with pytest.raises(SourceError):
                await src.search("x", 3)
        finally:
            mod.asyncio.sleep = orig  # type: ignore[assignment]


async def test_openalex_rebuilds_abstract_and_sends_no_personal_data() -> None:
    body = {
        "results": [
            {
                "id": "https://openalex.org/W1",
                "doi": "https://doi.org/10.5555/OA",
                "display_name": "Open work",
                "publication_year": 2022,
                "abstract_inverted_index": {"fusion": [1], "Rank": [0], "helps": [2]},
                "authorships": [{"author": {"display_name": "A. B"}}],
                "best_oa_location": {"pdf_url": "https://x.org/p.pdf", "license": "cc-by"},
                "open_access": {"is_oa": True},
                "cited_by_count": 3,
            }
        ]
    }
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json=body)

    async with _client(handler) as c:
        [p] = await OpenAlexSource(c).search("rank fusion", 2)
    assert p.abstract == "Rank fusion helps" and p.doi == "10.5555/oa" and p.openalex_id == "W1"
    assert p.pdf_url == "https://x.org/p.pdf" and p.open_access
    assert "mailto" not in str(seen[0].url) and "api_key" not in str(seen[0].url)


async def test_metadata_verification() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if "datacite" in str(req.url):
            kind = "Software" if req.url.path.endswith("zenodo.1") else "Text"
            title = "Hybrid Retrieval for RAG" if "zenodo" in req.url.path else "Unrelated"
            if req.url.path.endswith("10.1/missing"):
                return httpx.Response(404)
            return httpx.Response(
                200,
                json={
                    "data": {
                        "attributes": {"titles": [{"title": title}], "types": {"resourceTypeGeneral": kind}}
                    }
                },
            )
        if "crossref" in str(req.url):
            if req.url.path.endswith("10.1/good"):
                return httpx.Response(200, json={"message": {"title": ["Hybrid Retrieval for RAG"]}})
            if req.url.path.endswith("10.1/other"):
                return httpx.Response(200, json={"message": {"title": ["A completely different paper"]}})
            return httpx.Response(404)
        return httpx.Response(200, text=ARXIV_FEED)

    async with _client(handler) as c:
        arxiv = ArxivSource(c, interval_s=0)
        v = MetadataVerifier(c, arxiv)
        ok = await v.verify(CandidatePaper("Hybrid retrieval for RAG", "openalex", "q", doi="10.1/good"))
        assert ok.verified and ok.method == "crossref"
        mismatch = await v.verify(
            CandidatePaper("Hybrid retrieval for RAG", "openalex", "q", doi="10.1/other")
        )
        assert not mismatch.verified and "differs" in (mismatch.detail or "")
        # DOI unknown, arXiv id resolves with the same title -> verified via arXiv
        via_arxiv = await v.verify(
            CandidatePaper("Hybrid Retrieval for RAG", "s2", "q", doi="10.1/missing", arxiv_id="2401.12345")
        )
        assert via_arxiv.verified and via_arxiv.method == "arxiv" and via_arxiv.to_dict()["similarity"] == 1.0
        # DOIs Crossref does not know are looked up at DataCite (e.g. Zenodo); non-papers are excluded
        text_doi = await v.verify(
            CandidatePaper("Hybrid retrieval for RAG", "openalex", "q", doi="10.5281/zenodo.2")
        )
        assert text_doi.verified and text_doi.method == "datacite"
        software = await v.verify(
            CandidatePaper("Hybrid retrieval for RAG", "openalex", "q", doi="10.5281/zenodo.1")
        )
        assert not software.verified and "Software, not a paper" in (software.detail or "")
        none = await v.verify(CandidatePaper("Unknown", "s2", "q"))
        assert not none.verified and "no DOI or arXiv id" in (none.detail or "")


# ----------------------------------------------------------------------------- safe download


def _public(_: str) -> list[str]:
    return ["93.184.216.34"]


@pytest.mark.parametrize(
    ("url", "resolved", "message"),
    [
        ("http://example.org/a.pdf", ["93.184.216.34"], "only https"),
        ("ftp://example.org/a.pdf", ["93.184.216.34"], "only https"),
        ("https://user:pw@example.org/a.pdf", ["93.184.216.34"], "credentials"),
        ("https://internal.example/a.pdf", ["10.0.0.5"], "non-public"),
        ("https://local.example/a.pdf", ["127.0.0.1"], "non-public"),
        ("https://meta.example/a.pdf", ["169.254.169.254"], "non-public"),
        ("https://v6.example/a.pdf", ["::1"], "non-public"),
    ],
)
def test_ssrf_guard_rejects(url: str, resolved: list[str], message: str) -> None:
    with pytest.raises(fulltext.FetchError, match=message):
        fulltext.assert_public_url(url, lambda _: resolved)


def test_ssrf_guard_upgrades_arxiv_http() -> None:
    assert fulltext.assert_public_url("http://arxiv.org/pdf/1", _public).startswith("https://")


async def test_fetch_pdf_follows_safe_redirects_and_enforces_limits() -> None:
    pdf = make_pdf(["Hello world, this is a test document with some text."])

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "a.example":
            return httpx.Response(302, headers={"location": "https://b.example/final.pdf"})
        if req.url.host == "evil.example":
            return httpx.Response(302, headers={"location": "https://internal.example/x"})
        if req.url.host == "html.example":
            return httpx.Response(200, text="<html>not a pdf</html>")
        return httpx.Response(200, content=pdf)

    def resolver(host: str) -> list[str]:
        return ["10.0.0.1"] if host == "internal.example" else ["93.184.216.34"]

    async with _client(handler) as c:
        assert (
            await fulltext.fetch_pdf(c, "https://a.example/x.pdf", max_bytes=10**7, resolver=resolver) == pdf
        )
        with pytest.raises(fulltext.FetchError, match="non-public"):
            await fulltext.fetch_pdf(c, "https://evil.example/x", max_bytes=10**7, resolver=resolver)
        with pytest.raises(fulltext.FetchError, match="not a PDF"):
            await fulltext.fetch_pdf(c, "https://html.example/x", max_bytes=10**7, resolver=resolver)
        with pytest.raises(fulltext.FetchError, match="size limit"):
            await fulltext.fetch_pdf(c, "https://b.example/x.pdf", max_bytes=100, resolver=resolver)


# ----------------------------------------------------------------------------- PDF extraction


def test_pdf_extraction_sections_pages_and_references_cut() -> None:
    blocks, pages = fulltext.extract_blocks(make_pdf(PAPER_TEXT), max_pages=10)
    assert pages >= 1 and all(p >= 1 for p, _ in blocks)
    chunks = fulltext.chunk_blocks(blocks, "An abstract.")
    assert chunks[0].section == "Abstract" and chunks[0].page is None
    text = " ".join(c.content for c in chunks)
    assert "twelve points" in text and "Condorcet" not in text  # references are not indexed
    sections = {c.section for c in chunks}
    assert "3 Results" in sections and "5 Limitations" in sections
    assert [c.index for c in chunks] == list(range(len(chunks)))


# ----------------------------------------------------------------------------- quotes


def test_quote_location_is_whitespace_and_case_insensitive() -> None:
    assert (
        locate("The MODEL  achieves strong results", "Overall, the model achieves\nstrong results.")
        is not None
    )
    assert locate("too short", "too short") is None
    assert locate("a sentence that is not there at all", "Something else entirely here.") is None


def test_check_quotes_verifies_and_downgrades_unverified_limitations() -> None:
    passages = [
        PassageRef("P1", 11, 3, "Hybrid retrieval improved faithfulness by twelve points on our benchmark."),
        PassageRef("P2", 12, 5, "A limitation of our study is the small evaluation set."),
    ]
    draft = PaperAnalysisDraft.model_validate(
        {
            "methodology": "m",
            "findings": [
                {"statement": "s", "quote": "improved faithfulness by twelve points", "passage": "P2"},
                {"statement": "s", "quote": "retrieval is always better than anything", "passage": "P1"},
            ],
            "limitations": [
                {
                    "statement": "s",
                    "quote": "the small evaluation set",
                    "passage": "P2",
                    "stated_by_authors": True,
                },
                {
                    "statement": "s",
                    "quote": "authors ignored all latency concerns",
                    "passage": "P2",
                    "stated_by_authors": True,
                },
            ],
            "conclusions": "c",
            "relevance": "r",
        }
    )
    q = check_quotes(draft, passages)
    assert [x.verified for x in q] == [True, False, True, False]
    assert q[0].chunk_id == 11 and q[0].page == 3 and q[0].char_start is not None
    assert q[2].stated_by_authors is True and q[3].stated_by_authors is False


# ----------------------------------------------------------------------------- synthesis rules


def _draft(claims: list[dict[str, Any]]) -> SynthesisDraft:
    return SynthesisDraft.model_validate(
        {"overview": "o", "themes": [], "claims": claims, "open_questions": []}
    )


CTX = {
    "evidence_papers": {"E1": "p1", "E2": "p1", "E3": "p2"},
    "sub_question_ids": ["Q1", "Q2"],
    "included_papers": 4,
}


def _claim(kind: str, refs: list[tuple[str, str]], sq: list[str] | None = None) -> dict[str, Any]:
    return {
        "text": "t",
        "claim_type": kind,
        "sub_question_ids": sq or ["Q1"],
        "evidence": [{"id": i, "stance": st} for i, st in refs],
    }


def _results(draft: SynthesisDraft) -> dict[str, bool]:
    return {e.rule.id: e.passed for e in default_engine().evaluate("synthesis", draft, CTX)}


def test_synthesis_rules() -> None:
    good = _draft(
        [
            _claim("consensus", [("E1", "supports"), ("E3", "supports")], ["Q1"]),
            _claim("contradiction", [("E2", "supports"), ("E3", "contradicts")], ["Q2"]),
        ]
    )
    assert _results(good) == {
        "SYN-001": True,
        "SYN-002": True,
        "SYN-003": True,
        "SYN-004": True,
        "SYN-005": True,
    }
    bad = _draft(
        [
            _claim("consensus", [("E1", "supports"), ("E2", "supports")]),  # same paper twice
            _claim("contradiction", [("E1", "supports"), ("E2", "contradicts")]),  # same paper both sides
            _claim("finding", [("E42", "supports")]),
        ]
    )
    r = _results(bad)
    assert not r["SYN-001"] and not r["SYN-002"] and not r["SYN-003"] and not r["SYN-004"]


def test_deterministic_fixes_make_the_draft_compliant() -> None:
    draft = _draft(
        [
            _claim("consensus", [("E1", "supports"), ("E2", "supports")]),
            _claim("contradiction", [("E1", "supports"), ("E2", "contradicts")]),
            _claim("finding", [("E42", "supports")]),
            _claim("finding", [("E3", "supports"), ("E77", "supports")]),
        ]
    )
    actions = apply_deterministic_fixes(draft, CTX)
    kinds = [(a["claim"], a["action"]) for a in actions]
    assert (1, "reclassified") in kinds and (2, "reclassified") in kinds
    assert (3, "removed_uncited_claim") in kinds and (4, "dropped_unknown_evidence") in kinds
    assert [c.claim_type for c in draft.claims] == ["finding", "finding", "finding"]
    r = _results(draft)
    assert r["SYN-001"] and r["SYN-002"] and r["SYN-003"]


def test_literature_rule_catalogue_loads_with_parameters() -> None:
    rules = {r.id: r for r in default_engine().rules}
    assert rules["LIT-002"].params["min_papers"] == 3
    assert {r.applies_to for r in rules.values()} >= {"literature_review", "synthesis", "research_plan"}
    json.dumps([r.to_dict() for r in rules.values()])  # serialisable for /v1/rules


def test_control_characters_never_reach_stored_text() -> None:
    # A table in a real PDF (random-forest survey) extracted as "moonRF yes m m \x01n\x03 ... \x00 m-1",
    # and PostgreSQL text columns reject NUL: the literature stage failed while saving the passages.
    raw = "moonRF yes m m \x01n\x03 blbRF yes n m 1 – \x00 m−1 dacRF yes n K 0.63 n K\n" * 3
    cleaned = fulltext._clean_block(raw)
    assert "\x00" not in cleaned and "\x01" not in cleaned and "\x03" not in cleaned
    assert "moonRF yes m m n blbRF" in cleaned  # the readable text survives
    chunks = fulltext.chunk_blocks([(19, cleaned), (19, "More body text " * 10)], "Abs\x00tract text.")
    assert all("\x00" not in c.content for c in chunks)
    assert chunks[0].content == "Abs tract text."
    assert fulltext.strip_control_chars("tab\tand\nnewline") == "tab\tand\nnewline"


def test_database_errors_are_summarised_without_sql_or_parameters() -> None:
    from sqlalchemy.exc import DataError

    from app.orchestration.errors import public_error

    class NulError(Exception):
        pass

    exc = DataError(
        "insert into public.paper_chunks (content, embedding) values (%(c)s, %(v)s)",
        {"c": "secret passage text", "v": "[0.1, 0.2]"},
        NulError("PostgreSQL text fields cannot contain NUL (0x00) bytes"),
    )
    msg = public_error(exc)
    assert "NUL (0x00)" in msg and "worker log" in msg
    assert "insert into" not in msg and "secret passage" not in msg and "0.1" not in msg
    assert public_error(ValueError("plain message")) == "plain message"
    assert public_error(RuntimeError()) == "RuntimeError"
