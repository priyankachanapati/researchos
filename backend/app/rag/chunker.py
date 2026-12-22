"""Structure-aware chunking.

Design (documented in docs/RAG_ARCHITECTURE.md):
- Chunks never cross a section boundary, so every chunk has one precise heading path.
- Blocks (paragraphs, lists, fenced code) are packed whole up to TARGET_CHARS; a block is
  only split when it alone exceeds MAX_CHARS (code on line boundaries, prose on sentences).
- Consecutive chunks of one section overlap by the last block (if it is short), so a
  sentence that refers back ("this argument…") keeps its context.
- Sections shorter than MIN_SECTION_CHARS are merged into the next section of the same
  document instead of becoming tiny, low-signal chunks. The merged chunk takes the next
  (larger) section's heading path; the small section's own heading stays inline as text.
- Token counts are estimated as ceil(chars / 4) — the standard English/code heuristic;
  TARGET_CHARS keeps chunks (plus heading prefix) under the embedding model's 512 tokens.
"""

import math
import re
from dataclasses import dataclass

from app.rag.parsers import ParsedDocument, Section

TARGET_CHARS = 1600
MAX_CHARS = 2200
OVERLAP_MAX_CHARS = 350
MIN_SECTION_CHARS = 220
MIN_CHUNK_CHARS = 60


@dataclass(frozen=True)
class Chunk:
    index: int
    heading_path: str
    content: str
    has_code: bool

    @property
    def token_estimate(self) -> int:
        return max(1, math.ceil(len(self.content) / 4))


def _blocks(body: str) -> list[str]:
    """Split a section body into blocks; a fenced code block is always one block."""
    blocks: list[str] = []
    current: list[str] = []
    in_code = False
    for line in body.split("\n"):
        if line.strip().startswith("```"):
            if not in_code:
                if current and any(c.strip() for c in current):
                    blocks.append("\n".join(current).strip("\n"))
                current = [line]
                in_code = True
            else:
                current.append(line)
                blocks.append("\n".join(current))
                current = []
                in_code = False
            continue
        if not in_code and not line.strip():
            if current and any(c.strip() for c in current):
                blocks.append("\n".join(current).strip("\n"))
            current = []
            continue
        current.append(line)
    if current and any(c.strip() for c in current):
        tail = "\n".join(current).strip("\n")
        blocks.append(tail + ("\n```" if in_code else ""))
    return blocks


def _split_oversized(block: str) -> list[str]:
    if len(block) <= MAX_CHARS:
        return [block]
    is_code = block.startswith("```")
    if is_code:
        lines = block.split("\n")
        opener, body = lines[0], [ln for ln in lines[1:] if ln.strip() != "```"]
        pieces: list[str] = []
        cur: list[str] = []
        for ln in body:
            if cur and sum(len(x) + 1 for x in cur) + len(ln) > TARGET_CHARS:
                pieces.append(opener + "\n" + "\n".join(cur) + "\n```")
                cur = []
            cur.append(ln)
        if cur:
            pieces.append(opener + "\n" + "\n".join(cur) + "\n```")
        return pieces
    sentences = re.split(r"(?<=[.!?])\s+", block)
    pieces, cur_s = [], ""
    for s in sentences:
        if cur_s and len(cur_s) + len(s) + 1 > TARGET_CHARS:
            pieces.append(cur_s)
            cur_s = ""
        cur_s = f"{cur_s} {s}".strip()
        while len(cur_s) > MAX_CHARS:  # a single giant "sentence" (tables, URLs)
            pieces.append(cur_s[:TARGET_CHARS])
            cur_s = cur_s[TARGET_CHARS:]
    if cur_s:
        pieces.append(cur_s)
    return pieces


def _merge_small_sections(sections: list[Section]) -> list[Section]:
    merged: list[Section] = []
    pending: Section | None = None
    for sec in sections:
        if pending is not None:
            title = pending.headings[-1] if pending.headings else ""
            prefix = f"{title}:\n{pending.body}" if title else pending.body
            sec = Section(sec.headings, prefix + "\n\n" + sec.body)
            pending = None
        if len(sec.body) < MIN_SECTION_CHARS:
            pending = sec
            continue
        merged.append(sec)
    if pending is not None:
        if merged:
            last = merged[-1]
            merged[-1] = Section(last.headings, last.body + "\n\n" + pending.body)
        else:
            merged.append(pending)
    return merged


def chunk_document(doc: ParsedDocument) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section in _merge_small_sections(doc.sections):
        headings = section.headings or [doc.title]
        if headings[0] != doc.title:
            headings = [doc.title, *headings]
        heading_path = " › ".join(h for h in headings if h)
        blocks = [piece for b in _blocks(section.body) for piece in _split_oversized(b)]

        current: list[str] = []
        size = 0
        for block in blocks:
            if current and size + len(block) + 2 > TARGET_CHARS:
                chunks.append(_make(len(chunks), heading_path, current))
                last = current[-1]
                current = [last] if len(last) <= OVERLAP_MAX_CHARS and not last.startswith("```") else []
                size = sum(len(c) + 2 for c in current)
            current.append(block)
            size += len(block) + 2
        if current:
            chunk = _make(len(chunks), heading_path, current)
            if len(chunk.content) >= MIN_CHUNK_CHARS:
                chunks.append(chunk)
    return chunks


def _make(index: int, heading_path: str, blocks: list[str]) -> Chunk:
    content = "\n\n".join(blocks).strip()
    return Chunk(index=index, heading_path=heading_path, content=content, has_code="```" in content)


def embedding_text(doc_title: str, chunk: Chunk) -> str:
    """Text actually embedded: heading path gives the chunk its document context."""
    return f"{chunk.heading_path}\n\n{chunk.content}" if chunk.heading_path else chunk.content
