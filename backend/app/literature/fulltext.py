"""Open-access full text: safe PDF download, text extraction (PyMuPDF) and chunking.

PDF URLs come from third-party APIs, so the download is treated as untrusted:
- https only (http is upgraded for arxiv.org only), at most 3 redirects, each re-checked;
- the host must resolve to public addresses only (no loopback, private, link-local,
  reserved or multicast ranges): a crafted URL cannot reach internal services (SSRF);
- a size cap enforced while streaming, a timeout, and the body must start with `%PDF`.
Parsing is bounded by a page cap. Extracted text is stored as chunks for retrieval;
the PDF itself is not kept (only its SHA-256), and the UI shows short quotes with links
to the publisher or arXiv rather than redistributing the paper.
"""

import asyncio
import hashlib
import ipaddress
import re
import socket
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

MAX_REDIRECTS = 3
SECTION_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+|[IVX]+\.\s+)?"
    r"(abstract|introduction|related work|background|preliminaries|method(?:s|ology)?|approach|"
    r"model|experiments?|experimental setup|evaluation|results|analysis|discussion|limitations|"
    r"conclusions?|future work)\b",
    re.I,
)
STOP_RE = re.compile(r"^(?:\d+\.?\s+)?(references|bibliography|acknowledg(e)?ments?)\s*$", re.I)
CHUNK_TARGET = 1200
CHUNK_MAX = 1700


class FetchError(RuntimeError):
    pass


Resolver = Callable[[str], Sequence[str]]


def _resolve(host: str) -> list[str]:
    return [str(info[4][0]) for info in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)]


def assert_public_url(url: str, resolver: Resolver = _resolve) -> str:
    parts = urlsplit(url)
    if parts.scheme == "http" and parts.hostname and parts.hostname.endswith("arxiv.org"):
        url = "https" + url[4:]
        parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise FetchError("only https URLs are fetched")
    if parts.username or parts.password:
        raise FetchError("credentials in URL are not allowed")
    try:
        addresses = resolver(parts.hostname)
    except OSError as exc:
        raise FetchError(f"cannot resolve {parts.hostname}") from exc
    if not addresses:
        raise FetchError(f"cannot resolve {parts.hostname}")
    for addr in addresses:
        ip = ipaddress.ip_address(addr)
        if not ip.is_global or ip.is_multicast:
            raise FetchError(f"{parts.hostname} resolves to a non-public address")
    return url


async def fetch_pdf(
    client: httpx.AsyncClient,
    url: str,
    *,
    max_bytes: int,
    resolver: Resolver = _resolve,
) -> bytes:
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        current = await asyncio.to_thread(assert_public_url, current, resolver)
        async with client.stream("GET", current, follow_redirects=False) as resp:
            if resp.status_code in (301, 302, 303, 307, 308):
                location = resp.headers.get("location")
                if not location:
                    raise FetchError("redirect without location")
                current = urljoin(current, location)
                continue
            if resp.status_code != 200:
                raise FetchError(f"HTTP {resp.status_code}")
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise FetchError("PDF larger than the size limit")
            body = bytearray()
            async for part in resp.aiter_bytes():
                body.extend(part)
                if len(body) > max_bytes:
                    raise FetchError("PDF larger than the size limit")
        if not bytes(body[:1024]).lstrip().startswith(b"%PDF"):
            raise FetchError("response is not a PDF")
        return bytes(body)
    raise FetchError("too many redirects")


# ----------------------------------------------------------------------------- extraction


@dataclass
class PaperChunk:
    index: int
    section: str
    page: int | None
    content: str

    @property
    def token_estimate(self) -> int:
        return max(1, len(self.content) // 4)


# C0 control characters except tab/newline/carriage return. PDFs (tables, symbol fonts) can yield NUL
# (0x00), which PostgreSQL text columns reject, and other controls that only add noise.
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def strip_control_chars(text: str) -> str:
    """Text safe to store in Postgres: control characters (including NUL) become spaces."""
    return _CONTROL_RE.sub(" ", text)


def _clean_block(text: str) -> str:
    text = strip_control_chars(text)
    text = re.sub(r"-\n(?=[a-z])", "", text)  # de-hyphenate line breaks inside words
    text = re.sub(r"\s*\n\s*", " ", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def extract_blocks(pdf: bytes, max_pages: int) -> tuple[list[tuple[int, str]], int]:
    """(page, text) blocks in reading order, and the page count. Stops at References."""
    import pymupdf

    blocks: list[tuple[int, str]] = []
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:  # type: ignore[no-untyped-call]
        pages = doc.page_count
        for pno in range(min(pages, max_pages)):
            page = doc[pno]
            for b in page.get_text("blocks", sort=True):
                if len(b) < 7 or b[6] != 0:  # 0 = text block (1 = image)
                    continue
                text = _clean_block(str(b[4]))
                if len(text) < 3:
                    continue
                if STOP_RE.match(text):
                    return blocks, pages
                blocks.append((pno + 1, text))
    return blocks, pages


def chunk_blocks(blocks: Sequence[tuple[int, str]], abstract: str | None) -> list[PaperChunk]:
    chunks: list[PaperChunk] = []
    if abstract:
        chunks.append(PaperChunk(0, "Abstract", None, strip_control_chars(abstract)))
    section, buf, buf_page = "", "", None

    def flush() -> None:
        nonlocal buf, buf_page
        if len(buf) >= 40:
            chunks.append(PaperChunk(len(chunks), section, buf_page, buf.strip()))
        buf, buf_page = "", None

    for page, text in blocks:
        if len(text) < 80 and SECTION_RE.match(text):
            flush()
            section = text[:80]
            continue
        if len(text) > CHUNK_MAX:  # very long block: split on sentence boundaries
            for sentence in re.split(r"(?<=[.!?])\s+", text):
                if len(buf) + len(sentence) > CHUNK_TARGET and buf:
                    flush()
                buf_page = buf_page or page
                buf = f"{buf} {sentence}".strip()
            continue
        if len(buf) + len(text) > CHUNK_TARGET and buf:
            flush()
        buf_page = buf_page or page
        buf = f"{buf} {text}".strip()
    flush()
    return chunks


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
