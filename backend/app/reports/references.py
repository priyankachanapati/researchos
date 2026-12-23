"""Deterministic references (approved architecture §3: "references rendered deterministically from
paper metadata, never written by the LLM").

The Report agent cites papers only by key (`[P3]`, `[P1, P4]`). Here the keys are replaced by numbers
in order of first appearance, and the reference list is rendered from the stored, verified metadata
of exactly the cited papers. An unknown key is never rendered as a reference (REP-001 blocks it).
"""

import re
from collections.abc import Iterable, Mapping
from typing import Any

CITATION = re.compile(r"\[(P\d+(?:\s*,\s*P\d+)*)\]")


def cited_keys(texts: Iterable[str]) -> list[str]:
    """Paper keys in order of first appearance."""
    seen: list[str] = []
    for text in texts:
        for m in CITATION.finditer(text or ""):
            for key in re.split(r"\s*,\s*", m.group(1)):
                if key not in seen:
                    seen.append(key)
    return seen


def number_citations(text: str, numbers: Mapping[str, int]) -> str:
    """Replace `[P3, P1]` with `[2, 5]` (sorted numbers); unknown keys stay visible as `[P9?]`."""

    def repl(m: re.Match[str]) -> str:
        keys = re.split(r"\s*,\s*", m.group(1))
        known = sorted({numbers[k] for k in keys if k in numbers})
        unknown = [f"{k}?" for k in keys if k not in numbers]
        return "[" + ", ".join([*(str(n) for n in known), *unknown]) + "]"

    return CITATION.sub(repl, text or "")


def _author(name: str) -> str:
    parts = [p for p in name.replace(",", " ").split() if p]
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    initials = " ".join(f"{p[0]}." for p in parts[:-1] if p[0].isalpha())
    return f"{parts[-1]}, {initials}".strip().rstrip(",")


def format_authors(authors: list[Any]) -> str:
    names = [_author(str(a.get("name") or "") if isinstance(a, dict) else str(a)) for a in authors]
    names = [n for n in names if n]
    if not names:
        return "Anonymous"
    if len(names) > 20:  # APA 7: first 19, ellipsis, last
        names = [*names[:19], "…", names[-1]]
        return ", ".join(names)
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + ", & " + names[-1]


def render_reference(paper: Mapping[str, Any]) -> str:
    """APA-style entry from metadata only (missing fields are omitted, never guessed)."""
    year = paper.get("year") or "n.d."
    title = str(paper.get("title") or "Untitled").strip().rstrip(".")
    out = f"{format_authors(paper.get('authors') or [])} ({year}). {title}."
    if paper.get("venue"):
        out += f" {str(paper['venue']).strip().rstrip('.')}."
    if paper.get("doi"):
        out += f" https://doi.org/{paper['doi']}"
    elif paper.get("arxiv_id"):
        out += f" arXiv:{paper['arxiv_id']}. https://arxiv.org/abs/{paper['arxiv_id']}"
    elif paper.get("url"):
        out += f" {paper['url']}"
    return out


def build_references(
    texts: Iterable[str], papers: Mapping[str, Mapping[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """(reference list in citation order, key → number) for the keys that exist."""
    keys = [k for k in cited_keys(texts) if k in papers]
    numbers = {k: i for i, k in enumerate(keys, start=1)}
    refs = [
        {
            "number": numbers[k],
            "key": k,
            "paper_id": papers[k].get("id"),
            "text": render_reference(papers[k]),
            "doi": papers[k].get("doi"),
            "url": papers[k].get("url"),
        }
        for k in keys
    ]
    return refs, numbers
