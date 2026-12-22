"""Scholarly database clients: search (arXiv, Semantic Scholar, OpenAlex) and metadata
verification (Crossref for DOIs, arXiv for arXiv ids).

Design notes
- Every client takes an injected `httpx.AsyncClient`, so tests run against
  `httpx.MockTransport` with no network.
- Polite use: a per-source minimum interval between requests (arXiv asks for 3 s),
  a descriptive User-Agent, bounded retries on 429/5xx. No personal data is sent; an
  optional contact email (SCHOLARLY_CONTACT_EMAIL) is added only if configured.
- Responses are untrusted. They are parsed defensively and only known fields are kept.
- Anti-fabrication: a paper counts as *verified* only when its DOI resolves at Crossref
  or its arXiv id resolves at arXiv AND the registered title matches. Papers that only
  a search engine knows about are kept out of the evidence base.
"""

import asyncio
import logging
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Protocol

import httpx

logger = logging.getLogger("researchos.literature")

USER_AGENT = "ResearchOS/0.1 (academic research prototype; https://github.com/)"
TITLE_MATCH_THRESHOLD = 0.9
ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV_NS = "{http://arxiv.org/schemas/atom}"


class SourceError(RuntimeError):
    pass


@dataclass
class CandidatePaper:
    title: str
    source: str
    query: str
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    venue: str | None = None
    abstract: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    s2_id: str | None = None
    openalex_id: str | None = None
    url: str | None = None
    pdf_url: str | None = None
    open_access: bool = False
    license: str | None = None
    citation_count: int | None = None
    found_by: list[dict[str, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.found_by:
            self.found_by = [{"source": self.source, "query": self.query}]

    @property
    def dedupe_key(self) -> str:
        if self.doi:
            return f"doi:{self.doi}"
        if self.arxiv_id:
            return f"arxiv:{self.arxiv_id}"
        return f"title:{normalize_title(self.title)}"


# ----------------------------------------------------------------------------- normalisation


def normalize_doi(value: str | None) -> str | None:
    if not value:
        return None
    v = value.strip().lower()
    v = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", v)
    v = v.removeprefix("doi:").strip()
    return v if re.match(r"^10\.\d{4,9}/\S+$", v) else None


def normalize_arxiv(value: str | None) -> str | None:
    if not value:
        return None
    v = value.strip()
    v = re.sub(r"^(https?://)?(www\.)?arxiv\.org/(abs|pdf)/", "", v, flags=re.I)
    v = re.sub(r"^arxiv:", "", v, flags=re.I).removesuffix(".pdf")
    v = re.sub(r"v\d+$", "", v)
    if re.match(r"^\d{4}\.\d{4,5}$", v) or re.match(r"^[a-z\-]+(\.[A-Z]{2})?/\d{7}$", v):
        return v
    return None


def normalize_title(title: str) -> str:
    t = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", t)).strip()


def title_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, normalize_title(a), normalize_title(b)).ratio()


def clean_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    v = re.sub(r"<[^>]+>", " ", value)  # JATS/HTML tags in abstracts
    v = re.sub(r"\s+", " ", v).strip()
    return v or None


def merge_candidates(cands: Sequence[CandidatePaper]) -> list[CandidatePaper]:
    """Deduplicate by DOI, then arXiv id, then normalised title; merge fields."""
    merged: list[CandidatePaper] = []
    index: dict[str, CandidatePaper] = {}
    for c in cands:
        keys = [
            k
            for k in (
                f"doi:{c.doi}" if c.doi else None,
                f"arxiv:{c.arxiv_id}" if c.arxiv_id else None,
                f"title:{normalize_title(c.title)}",
            )
            if k
        ]
        target = next((index[k] for k in keys if k in index), None)
        if target is None:
            target = CandidatePaper(**{**c.__dict__, "found_by": list(c.found_by)})
            merged.append(target)
        else:
            for attr in (
                "doi",
                "arxiv_id",
                "s2_id",
                "openalex_id",
                "year",
                "venue",
                "url",
                "pdf_url",
                "license",
                "citation_count",
            ):
                if getattr(target, attr) in (None, "") and getattr(c, attr) not in (None, ""):
                    setattr(target, attr, getattr(c, attr))
            if c.abstract and (not target.abstract or len(c.abstract) > len(target.abstract)):
                target.abstract = c.abstract
            if not target.authors and c.authors:
                target.authors = c.authors
            target.open_access = target.open_access or c.open_access
            for f in c.found_by:
                if f not in target.found_by:
                    target.found_by.append(f)
        for k in [
            f"doi:{target.doi}" if target.doi else None,
            f"arxiv:{target.arxiv_id}" if target.arxiv_id else None,
            f"title:{normalize_title(target.title)}",
        ]:
            if k:
                index[k] = target
    return merged


# ----------------------------------------------------------------------------- HTTP helpers


class _Pacer:
    """Minimum interval between requests to one service (shared by all callers)."""

    def __init__(self, interval_s: float) -> None:
        self.interval = interval_s
        self._last = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self._lock:
            delay = self._last + self.interval - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            self._last = time.monotonic()


async def _get(
    client: httpx.AsyncClient,
    pacer: _Pacer,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    retries: int = 2,
    backoff_s: float = 2.0,
) -> httpx.Response:
    last: str = ""
    for attempt in range(retries + 1):
        await pacer.wait()
        try:
            resp = await client.get(url, params=params, headers=headers)
        except httpx.HTTPError as exc:
            last = f"{type(exc).__name__}"
        else:
            if resp.status_code == 429 or resp.status_code >= 500:
                last = f"HTTP {resp.status_code}"
                retry_after = resp.headers.get("retry-after", "")
                wait = float(retry_after) if retry_after.isdigit() else backoff_s * (2**attempt)
                if attempt < retries:
                    await asyncio.sleep(min(wait, 20.0))
                    continue
            return resp
        if attempt < retries:
            await asyncio.sleep(backoff_s * (2**attempt))
    raise SourceError(last or "request failed")


class ScholarlySource(Protocol):
    name: str

    async def search(self, query: str, limit: int) -> list[CandidatePaper]: ...


# ----------------------------------------------------------------------------- arXiv


def _parse_arxiv_feed(xml_text: str, query: str) -> list[CandidatePaper]:
    # The stdlib parser never resolves external entities (no XXE), and expat >= 2.4.1
    # (2.10 here) limits entity expansion (billion laughs), so ElementTree is safe here.
    root = ET.fromstring(xml_text)  # noqa: S314
    out: list[CandidatePaper] = []
    for entry in root.findall(f"{ATOM}entry"):
        title = clean_text(entry.findtext(f"{ATOM}title"))
        arxiv_id = normalize_arxiv(entry.findtext(f"{ATOM}id"))
        if not title or not arxiv_id:
            continue
        published = entry.findtext(f"{ATOM}published") or ""
        doi = normalize_doi(entry.findtext(f"{ARXIV_NS}doi"))
        venue = clean_text(entry.findtext(f"{ARXIV_NS}journal_ref"))
        out.append(
            CandidatePaper(
                title=title,
                source="arxiv",
                query=query,
                authors=[
                    a
                    for a in (clean_text(n.findtext(f"{ATOM}name")) for n in entry.findall(f"{ATOM}author"))
                    if a
                ],
                year=int(published[:4]) if published[:4].isdigit() else None,
                venue=venue or "arXiv",
                abstract=clean_text(entry.findtext(f"{ATOM}summary")),
                doi=doi,
                arxiv_id=arxiv_id,
                url=f"https://arxiv.org/abs/{arxiv_id}",
                pdf_url=f"https://arxiv.org/pdf/{arxiv_id}",
                open_access=True,
                license=None,
            )
        )
    return out


class ArxivSource:
    name = "arxiv"
    BASE = "https://export.arxiv.org/api/query"

    def __init__(self, client: httpx.AsyncClient, interval_s: float = 3.1) -> None:
        self._client = client
        self._pacer = _Pacer(interval_s)

    async def search(self, query: str, limit: int) -> list[CandidatePaper]:
        terms = " AND ".join(f"all:{t}" for t in re.findall(r"[A-Za-z0-9\-]+", query)[:8])
        resp = await _get(
            self._client,
            self._pacer,
            self.BASE,
            params={"search_query": terms or query, "max_results": limit, "sortBy": "relevance"},
        )
        if resp.status_code != 200:
            raise SourceError(f"HTTP {resp.status_code}")
        return _parse_arxiv_feed(resp.text, query)

    async def lookup(self, arxiv_id: str) -> CandidatePaper | None:
        resp = await _get(
            self._client, self._pacer, self.BASE, params={"id_list": arxiv_id, "max_results": 1}
        )
        if resp.status_code != 200:
            raise SourceError(f"HTTP {resp.status_code}")
        found = _parse_arxiv_feed(resp.text, f"id:{arxiv_id}")
        return found[0] if found else None


# ----------------------------------------------------------------------------- Semantic Scholar


class SemanticScholarSource:
    name = "semantic_scholar"
    BASE = "https://api.semanticscholar.org/graph/v1/paper/search"
    FIELDS = "title,abstract,year,venue,authors,externalIds,citationCount,openAccessPdf,url"

    def __init__(
        self, client: httpx.AsyncClient, api_key: str | None = None, interval_s: float | None = None
    ) -> None:
        self._client = client
        self._headers = {"x-api-key": api_key} if api_key else {}
        self._pacer = _Pacer(interval_s if interval_s is not None else (1.0 if api_key else 1.5))

    async def search(self, query: str, limit: int) -> list[CandidatePaper]:
        resp = await _get(
            self._client,
            self._pacer,
            self.BASE,
            params={"query": query, "limit": limit, "fields": self.FIELDS},
            headers=self._headers,
        )
        if resp.status_code != 200:
            raise SourceError(f"HTTP {resp.status_code}")
        out: list[CandidatePaper] = []
        for item in (resp.json().get("data") or [])[:limit]:
            if not isinstance(item, dict) or not clean_text(item.get("title")):
                continue
            ext = item.get("externalIds") or {}
            oa = item.get("openAccessPdf") or {}
            arxiv_id = normalize_arxiv(ext.get("ArXiv"))
            out.append(
                CandidatePaper(
                    title=clean_text(item["title"]) or "",
                    source=self.name,
                    query=query,
                    authors=[
                        a["name"] for a in item.get("authors") or [] if isinstance(a, dict) and a.get("name")
                    ],
                    year=item.get("year") if isinstance(item.get("year"), int) else None,
                    venue=clean_text(item.get("venue")),
                    abstract=clean_text(item.get("abstract")),
                    doi=normalize_doi(ext.get("DOI")),
                    arxiv_id=arxiv_id,
                    s2_id=item.get("paperId"),
                    url=item.get("url"),
                    pdf_url=(f"https://arxiv.org/pdf/{arxiv_id}" if arxiv_id else None)
                    or oa.get("url")
                    or None,
                    open_access=bool(oa.get("url")) or arxiv_id is not None,
                    license=oa.get("license") if isinstance(oa.get("license"), str) else None,
                    citation_count=item.get("citationCount")
                    if isinstance(item.get("citationCount"), int)
                    else None,
                )
            )
        return out


# ----------------------------------------------------------------------------- OpenAlex


def _openalex_abstract(inv: Any) -> str | None:
    if not isinstance(inv, dict) or not inv:
        return None
    positions: list[tuple[int, str]] = []
    for word, idxs in inv.items():
        if isinstance(idxs, list):
            positions.extend((i, word) for i in idxs if isinstance(i, int))
    return clean_text(" ".join(w for _, w in sorted(positions))) if positions else None


class OpenAlexSource:
    name = "openalex"
    BASE = "https://api.openalex.org/works"
    SELECT = (
        "id,doi,display_name,publication_year,ids,primary_location,best_oa_location,"
        "authorships,cited_by_count,abstract_inverted_index,open_access"
    )

    def __init__(
        self, client: httpx.AsyncClient, api_key: str | None = None, contact_email: str | None = None
    ) -> None:
        self._client = client
        self._extra = {k: v for k, v in (("api_key", api_key), ("mailto", contact_email)) if v}
        self._pacer = _Pacer(0.2)

    async def search(self, query: str, limit: int) -> list[CandidatePaper]:
        resp = await _get(
            self._client,
            self._pacer,
            self.BASE,
            params={"search": query, "per_page": limit, "select": self.SELECT, **self._extra},
        )
        if resp.status_code != 200:
            raise SourceError(f"HTTP {resp.status_code}")
        out: list[CandidatePaper] = []
        for item in (resp.json().get("results") or [])[:limit]:
            if not isinstance(item, dict) or not clean_text(item.get("display_name")):
                continue
            ids = item.get("ids") or {}
            best = item.get("best_oa_location") or {}
            primary = item.get("primary_location") or {}
            src = primary.get("source") or {}
            arxiv_id = None
            for loc in (best, primary):
                landing = (loc or {}).get("landing_page_url") or ""
                if "arxiv.org" in landing:
                    arxiv_id = normalize_arxiv(landing)
            out.append(
                CandidatePaper(
                    title=clean_text(item["display_name"]) or "",
                    source=self.name,
                    query=query,
                    authors=[
                        a["author"]["display_name"]
                        for a in item.get("authorships") or []
                        if isinstance(a, dict)
                        and isinstance(a.get("author"), dict)
                        and a["author"].get("display_name")
                    ],
                    year=item.get("publication_year")
                    if isinstance(item.get("publication_year"), int)
                    else None,
                    venue=clean_text(src.get("display_name")) if isinstance(src, dict) else None,
                    abstract=_openalex_abstract(item.get("abstract_inverted_index")),
                    doi=normalize_doi(item.get("doi") or ids.get("doi")),
                    arxiv_id=arxiv_id,
                    openalex_id=str(item.get("id") or "").rsplit("/", 1)[-1] or None,
                    url=(item.get("doi") or best.get("landing_page_url") or item.get("id")),
                    pdf_url=(f"https://arxiv.org/pdf/{arxiv_id}" if arxiv_id else None)
                    or best.get("pdf_url"),
                    open_access=bool((item.get("open_access") or {}).get("is_oa")),
                    license=best.get("license") if isinstance(best.get("license"), str) else None,
                    citation_count=item.get("cited_by_count")
                    if isinstance(item.get("cited_by_count"), int)
                    else None,
                )
            )
        return out


# ----------------------------------------------------------------------------- verification


@dataclass
class Verification:
    verified: bool
    method: str  # crossref | arxiv | none
    matched_title: str | None = None
    similarity: float | None = None
    detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "verified": self.verified,
            "method": self.method,
            "matched_title": self.matched_title,
            "similarity": None if self.similarity is None else round(self.similarity, 3),
            "detail": self.detail,
            "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }


# DataCite resource types that are not papers: such records are real, but not literature.
NON_PAPER_TYPES = {
    "Dataset",
    "Software",
    "Image",
    "Audiovisual",
    "Sound",
    "Model",
    "Workflow",
    "PhysicalObject",
    "InteractiveResource",
    "Service",
    "Collection",
    "Event",
}


class MetadataVerifier:
    """Checks that a paper's identifier resolves at its registry and the title matches.

    DOIs are registered by Crossref (most publishers) or DataCite (Zenodo, institutional
    repositories, arXiv's own DOIs): a DOI unknown to Crossref is looked up at DataCite.
    DataCite records typed as datasets, software, etc. resolve but are not papers, so they
    are reported as such and not counted as verified literature.
    """

    CROSSREF = "https://api.crossref.org/works/"
    DATACITE = "https://api.datacite.org/dois/"

    def __init__(self, client: httpx.AsyncClient, arxiv: ArxivSource) -> None:
        self._client = client
        self._arxiv = arxiv
        self._pacer = _Pacer(0.25)

    async def verify(self, paper: CandidatePaper) -> Verification:
        notes: list[str] = []
        if paper.doi:
            try:
                resp = await _get(self._client, self._pacer, self.CROSSREF + paper.doi, retries=1)
                if resp.status_code == 200:
                    titles = (resp.json().get("message") or {}).get("title") or []
                    registered = clean_text(titles[0]) if titles else None
                    if registered:
                        sim = title_similarity(paper.title, registered)
                        if sim >= TITLE_MATCH_THRESHOLD:
                            return Verification(True, "crossref", registered, sim)
                        notes.append(f"Crossref title differs (similarity {sim:.2f})")
                elif resp.status_code == 404:
                    datacite = await self._datacite(paper)
                    if datacite.verified or datacite.method == "datacite":
                        return datacite
                    notes.append(
                        "DOI not found at Crossref" + (f"; {datacite.detail}" if datacite.detail else "")
                    )
                else:
                    notes.append(f"Crossref HTTP {resp.status_code}")
            except SourceError as exc:
                notes.append(f"Crossref unavailable ({exc})")
        if paper.arxiv_id:
            try:
                found = await self._arxiv.lookup(paper.arxiv_id)
                if found is not None:
                    sim = title_similarity(paper.title, found.title)
                    if sim >= TITLE_MATCH_THRESHOLD:
                        return Verification(True, "arxiv", found.title, sim)
                    notes.append(f"arXiv title differs (similarity {sim:.2f})")
                else:
                    notes.append("arXiv id not found")
            except SourceError as exc:
                notes.append(f"arXiv unavailable ({exc})")
        if not paper.doi and not paper.arxiv_id:
            notes.append("no DOI or arXiv id to verify")
        return Verification(False, "none", detail="; ".join(notes) or None)

    async def _datacite(self, paper: CandidatePaper) -> Verification:
        """method "datacite" means DataCite answered (verified or definitively not a paper)."""
        try:
            resp = await _get(self._client, self._pacer, self.DATACITE + str(paper.doi), retries=1)
        except SourceError as exc:
            return Verification(False, "none", detail=f"DataCite unavailable ({exc})")
        if resp.status_code != 200:
            return Verification(False, "none", detail="not found at DataCite" if resp.status_code == 404 else
                                f"DataCite HTTP {resp.status_code}")  # fmt: skip
        attrs = (resp.json().get("data") or {}).get("attributes") or {}
        titles = attrs.get("titles") or []
        registered = clean_text(titles[0].get("title")) if titles and isinstance(titles[0], dict) else None
        kind = str((attrs.get("types") or {}).get("resourceTypeGeneral") or "")
        if not registered:
            return Verification(False, "none", detail="DataCite record has no title")
        sim = title_similarity(paper.title, registered)
        if sim < TITLE_MATCH_THRESHOLD:
            return Verification(
                False, "datacite", registered, sim, f"DataCite title differs (similarity {sim:.2f})"
            )
        if kind in NON_PAPER_TYPES:
            return Verification(
                False, "datacite", registered, sim, f"registered at DataCite as {kind}, not a paper"
            )
        return Verification(True, "datacite", registered, sim)
