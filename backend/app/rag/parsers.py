"""Documentation parsers → a common, structure-preserving representation.

Every format is converted to a list of `Section`s. A section is the text under one
heading, with its full heading path ("Tutorial › Classes › Inheritance"). Body text
is normalised Markdown: prose paragraphs separated by blank lines and code kept in
``` fences, so the chunker never splits inside a code example.

Supported: Markdown / MyST (PyTorch) / MDX (LangChain), reStructuredText (Python,
scikit-learn, PyTorch tutorials), Jupyter notebooks (TensorFlow) and sphinx-gallery
Python scripts (PyTorch tutorials). Markup that carries no retrievable meaning
(toctrees, images, autosummary tables, JSX wrappers) is dropped; admonitions keep
their text; autodoc directives become "API reference: <name>" so the symbol stays
searchable.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

FENCE_RE = re.compile(r"^(\s*)(`{3,}|~{3,})(.*)$")


@dataclass
class Section:
    headings: list[str]
    body: str

    @property
    def heading_path(self) -> str:
        return " › ".join(h for h in self.headings if h)


@dataclass
class ParsedDocument:
    title: str
    sections: list[Section] = field(default_factory=list)


class _SectionBuilder:
    """Accumulates body lines under a heading stack."""

    def __init__(self) -> None:
        self.stack: list[tuple[int, str]] = []
        self.lines: list[str] = []
        self.sections: list[Section] = []

    def heading(self, level: int, text: str) -> None:
        self.flush()
        while self.stack and self.stack[-1][0] >= level:
            self.stack.pop()
        self.stack.append((level, clean_inline(text)))

    def add(self, line: str) -> None:
        self.lines.append(line)

    def flush(self) -> None:
        body = _collapse_blank_lines("\n".join(self.lines)).strip("\n")
        if body.strip():
            self.sections.append(Section([h for _, h in self.stack], body))
        self.lines = []

    def finish(self) -> list[Section]:
        self.flush()
        return self.sections


def _collapse_blank_lines(text: str) -> str:
    return re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", text)


# --------------------------------------------------------------------------- inline cleanup

_MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_RST_ROLE = re.compile(r":[a-zA-Z0-9_.+-]+(?::[a-zA-Z0-9_.+-]+)*:`([^`]+)`")
_MYST_ROLE = re.compile(r"\{[a-zA-Z0-9_.:+-]+\}`([^`]+)`")
_RST_LINK = re.compile(r"`([^`<]+?)\s*<[^>]+>`__?")
_RST_REF = re.compile(r"`([^`]+)`_")
_HTML_TAG = re.compile(r"</?[A-Za-z][A-Za-z0-9.-]*(?:\s[^<>]*?)?/?>")


def _role_text(match: re.Match[str]) -> str:
    inner = match.group(1)
    target = re.match(r"(.*?)\s*<([^>]+)>$", inner)  # :ref:`Title <target>`
    inner = target.group(1) if target and target.group(1) else (target.group(2) if target else inner)
    return inner.lstrip("~!")


def _label(kind: str, rest: str = "") -> str:
    """'Note: rest' or 'Note:' (an admonition label stays recognisable as a label)."""
    rest = clean_inline(rest)
    return f"{kind.capitalize()}: {rest}" if rest else f"{kind.capitalize()}:"


def clean_inline(text: str) -> str:
    text = _MD_IMAGE.sub("", text)
    text = _MD_LINK.sub(r"\1", text)
    text = _RST_ROLE.sub(_role_text, text)
    text = _MYST_ROLE.sub(_role_text, text)
    text = _RST_LINK.sub(r"\1", text)
    text = _RST_REF.sub(r"\1", text)
    text = _HTML_TAG.sub("", text)
    text = text.replace("``", "`")
    return text.strip()


# --------------------------------------------------------------------------- Markdown / MyST / MDX

_MYST_DROP = {
    "toctree",
    "autosummary",
    "currentmodule",
    "contents",
    "image",
    "figure",
    "raw",
    "include",
    "py:currentmodule",
    "automodule",
    "only",
    "glossary",
}
_ADMONITIONS = {
    "note",
    "warning",
    "tip",
    "important",
    "seealso",
    "caution",
    "attention",
    "danger",
    "hint",
    "info",
    "check",
    "example",
    "deprecated",
    "versionadded",
    "versionchanged",
    "admonition",
    "dropdown",
    "topic",
    "error",
    "success",
    "question",
}
_AUTODOC = re.compile(r"^\s*\.\. auto(?:function|class|method|module|data|attribute|exception)::\s*(\S+)")


def parse_markdown(
    text: str,
    *,
    fallback_title: str,
    include_resolver: Callable[[str], str | None] | None = None,
    keep_language_blocks: tuple[str, ...] = ("python",),
) -> ParsedDocument:
    text = text.replace("\r\n", "\n")
    title = fallback_title

    # YAML front matter
    fm = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if fm:
        m = re.search(r'^title:\s*["\']?(.+?)["\']?\s*$', fm.group(1), re.M)
        if m:
            title = m.group(1).strip()
        text = text[fm.end() :]

    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)  # HTML comments (licence headers)
    text = re.sub(r"\{/\*.*?\*/\}", "", text, flags=re.S)  # MDX comments
    # Multi-line embeds (iframes, videos, images) carry no retrievable text.
    text = re.sub(
        r"<(iframe|video|img|picture|source|audio)\b[^>]*?/?>(?:.*?</\1>)?", "", text, flags=re.S | re.I
    )
    text = _strip_callouts(text)

    builder = _SectionBuilder()
    lines = text.split("\n")
    i = 0
    first_h1_seen = False
    in_fence: str | None = None
    fence_lang = ""
    skip_block_until: str | None = None  # dropped language block (e.g. ':::js')
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if in_fence is not None:
            if stripped.startswith(in_fence) and stripped.strip("`~") == "":
                builder.add("```")
                in_fence = None
            else:
                builder.add(line)
            i += 1
            continue

        if skip_block_until is not None:
            if stripped == skip_block_until:
                skip_block_until = None
            i += 1
            continue

        # LangChain language blocks: ':::python' ... ':::'
        lang_block = re.match(r"^:::(python|js|javascript|typescript)\s*$", stripped)
        if lang_block:
            if lang_block.group(1) not in keep_language_blocks:
                skip_block_until = ":::"
            i += 1
            continue
        if stripped == ":::":
            i += 1
            continue

        # MyST colon directives  :::{note}  ... :::
        colon_dir = re.match(r"^:{3,}\{([\w:-]+)\}\s*(.*)$", stripped)
        if colon_dir:
            name = colon_dir.group(1)
            if name in _ADMONITIONS:
                builder.add(_label(name, colon_dir.group(2)))
            i += 1
            continue

        fence = FENCE_RE.match(line)
        if fence:
            marker, info = fence.group(2), fence.group(3).strip()
            directive = re.match(r"^\{([\w:-]+)\}\s*(.*)$", info)
            if directive:  # MyST fenced directive  ```{note}
                name, arg = directive.group(1), directive.group(2)
                end = _find_fence_end(lines, i + 1, marker)
                inner = [ln for ln in lines[i + 1 : end] if not re.match(r"^:\w[\w-]*:", ln.strip())]
                if name in ("code-block", "code", "sourcecode", "testcode", "doctest"):
                    builder.add(f"```{arg}")
                    for ln in inner:
                        builder.add(ln)
                    builder.add("```")
                elif name == "math":
                    builder.add(" ".join(ln.strip() for ln in inner))
                elif name == "eval-rst":
                    rst = parse_rst("\n".join(inner), fallback_title="")
                    for sec in rst.sections:
                        builder.add(sec.body)
                elif name in _ADMONITIONS:
                    prefix = f"{name.capitalize()}: " if name not in ("dropdown", "admonition") else ""
                    builder.add(prefix + clean_inline(arg))
                    for ln in inner:
                        builder.add(clean_inline(ln))
                # everything else (toctree, autosummary, image...) is dropped
                i = end + 1
                continue
            in_fence = marker
            fence_lang = info.split()[0] if info else ""
            builder.add(f"```{fence_lang}")
            i += 1
            continue

        # FastAPI: code includes {* ../../docs_src/x.py hl[3] *}
        inc = re.match(r"^\{\*\s*(\S+)(?:\s+[^*]*)?\*\}\s*$", stripped)
        if inc:
            code = include_resolver(inc.group(1)) if include_resolver else None
            if code:
                builder.add("```python")
                builder.add(code.rstrip("\n"))
                builder.add("```")
            i += 1
            continue

        # FastAPI / mkdocs admonitions:  /// tip | Title   …   ///   and  !!! note
        adm = re.match(r"^(?:///|!!!|\?\?\?)\s*(\w+)?(?:\s*\|\s*(.*))?$", stripped)
        if adm and (stripped.startswith("///") or stripped.startswith("!!!") or stripped.startswith("???")):
            if adm.group(1):
                label = adm.group(2) or adm.group(1).capitalize()
                builder.add(f"{clean_inline(label)}:")
            i += 1
            continue

        # MDX imports/exports, MyST labels, HF autodoc
        if re.match(r"^(import|export)\s.+", stripped) and not line.startswith(" "):
            i += 1
            continue
        if re.match(r"^\([\w:.-]+\)=$", stripped):
            i += 1
            continue
        autodoc = re.match(r"^\[\[autodoc\]\]\s*(\S+)", stripped)
        if autodoc:
            builder.add(f"API reference: {autodoc.group(1)}")
            i += 1
            continue

        heading = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if heading:
            level = len(heading.group(1))
            text_h = re.sub(r"\s*\{#[^}]+\}\s*$", "", heading.group(2))  # {#anchor}
            if level == 1 and not first_h1_seen and fallback_title == title:
                title = clean_inline(text_h)
                first_h1_seen = True
            builder.heading(level, text_h)
            i += 1
            continue

        # HF option tabs: <hfoption id="PyTorch">
        opt = re.search(r'<hfoption id="([^"]+)">', stripped)
        if opt:
            builder.add(f"{opt.group(1)}:")
            i += 1
            continue
        # Mintlify components carrying a title, e.g. <Accordion title="...">, <Tab title="...">
        titled = re.match(r'^<([A-Z][A-Za-z]*)\s+title="([^"]+)"', stripped)
        if titled:
            builder.add(f"{titled.group(2)}:")
            i += 1
            continue

        cleaned = clean_inline(line) if stripped else ""
        if cleaned or not stripped:
            builder.add(cleaned)
        i += 1

    sections = builder.finish()
    return ParsedDocument(title=clean_inline(title) or fallback_title, sections=sections)


_CALLOUT = re.compile(r"^>\s*\[!(\w+)\]\s*(.*)$")


def _strip_callouts(text: str) -> str:
    """GitHub-style callouts. `> [!TIP]` keeps its text; `> [!AgentPrompt]` blocks are
    instructions addressed to AI assistants, not documentation, so they are dropped
    (they would otherwise be retrievable prompt-injection text)."""
    out: list[str] = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        m = _CALLOUT.match(lines[i].strip())
        if m:
            kind, rest = m.group(1), m.group(2)
            j = i + 1
            body = []
            while j < len(lines) and lines[j].lstrip().startswith(">"):
                body.append(re.sub(r"^\s*>\s?", "", lines[j]))
                j += 1
            if kind.lower() not in {"agentprompt", "agent", "prompt"}:
                out.append(_label(kind, rest))
                out.extend(body)
            i = j
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def _find_fence_end(lines: list[str], start: int, marker: str) -> int:
    for j in range(start, len(lines)):
        if lines[j].strip().startswith(marker) and lines[j].strip().strip("`~") == "":
            return j
    return len(lines)


# --------------------------------------------------------------------------- reStructuredText

_RST_ADORN = set("=-~^\"'`#*+_:.<>")
_RST_DIRECTIVE = re.compile(r"^(\s*)\.\.\s+([\w:-]+)::\s*(.*)$")
_RST_CODE_DIRECTIVES = {
    "code-block",
    "code",
    "sourcecode",
    "testcode",
    "doctest",
    "ipython",
    "literalinclude",
}
_RST_TEXT_DIRECTIVES = _ADMONITIONS | {
    "rubric",
    "centered",
    "math",
    "container",
    "sidebar",
    "plot",
    "tab",
    "tabs",
    "tab-item",
    "tab-set",
    "grid",
    "grid-item",
    "grid-item-card",
    "card",
    "list-table",
    "table",
    "csv-table",
    "highlights",
    "epigraph",
    "currentmodule-ignore",
}


def _is_adornment(line: str) -> bool:
    s = line.rstrip()
    return len(s) >= 3 and len(set(s)) == 1 and s[0] in _RST_ADORN


def parse_rst(text: str, *, fallback_title: str) -> ParsedDocument:
    lines = text.replace("\r\n", "\n").replace("\t", "    ").split("\n")
    builder = _SectionBuilder()
    styles: list[tuple[str, bool]] = []  # heading adornment styles in order of first appearance
    title = fallback_title
    i = 0
    n = len(lines)

    def indent_of(s: str) -> int:
        return len(s) - len(s.lstrip(" "))

    def block_end(start: int, base_indent: int) -> int:
        """Index just past an indented block that starts at `start`."""
        j = start
        while j < n and (not lines[j].strip() or indent_of(lines[j]) > base_indent):
            j += 1
        while j > start and not lines[j - 1].strip():
            j -= 1
        return j

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Headings: optional overline, title, underline
        if stripped and i + 1 < n:
            over = _is_adornment(line) and i + 2 < n and _is_adornment(lines[i + 2]) and lines[i + 1].strip()
            under = (
                not _is_adornment(line)
                and indent_of(line) == 0
                and _is_adornment(lines[i + 1])
                and len(lines[i + 1].rstrip()) >= len(stripped) - 1
            )
            if over or under:
                heading_text = lines[i + 1].strip() if over else stripped
                style = ((lines[i + 1] if not over else line).strip()[0], bool(over))
                if style not in styles:
                    styles.append(style)
                level = styles.index(style) + 1
                if level == 1 and title == fallback_title:
                    title = clean_inline(heading_text)
                builder.heading(level, heading_text)
                i += 3 if over else 2
                continue

        directive = _RST_DIRECTIVE.match(line)
        if directive:
            base, name, arg = indent_of(line), directive.group(2).lower(), directive.group(3).strip()
            end = block_end(i + 1, base)
            body = [ln for ln in lines[i + 1 : end] if not re.match(r"^\s*:[\w -]+:", ln)]
            body_text = _dedent(body)
            if name in _RST_CODE_DIRECTIVES:
                if name != "literalinclude":
                    lang = arg.split()[0] if arg else ""
                    builder.add(f"```{lang}")
                    builder.add(body_text)
                    builder.add("```")
            elif name.startswith("auto") or name.startswith("py:"):
                builder.add(f"API reference: {arg}")
            elif name in _RST_TEXT_DIRECTIVES:
                label = (
                    "" if name in {"container", "tab-set", "grid", "list-table", "table", "math"} else name
                )
                head = _label(label, arg) if label else clean_inline(arg)
                if head:
                    builder.add(head)
                inner = parse_rst(body_text, fallback_title="") if body_text.strip() else None
                if inner:
                    for sec in inner.sections:
                        builder.add(sec.body)
                        builder.add("")
            # toctree, image, figure, include, only-raw, testsetup, index… are dropped
            i = end
            continue

        # Comments and link targets: '.. _label:'  '..'  '.. |sub| replace::'
        if stripped.startswith(".."):
            end = block_end(i + 1, indent_of(line))
            i = end
            continue

        # Literal block introduced by '::'
        if stripped.endswith("::") and not stripped.startswith(".."):
            para = stripped[:-2].rstrip() if not stripped.endswith(" ::") else stripped[:-3].rstrip()
            if para:
                builder.add(clean_inline(para + (":" if not stripped.endswith(" ::") else "")))
            j = i + 1
            while j < n and not lines[j].strip():
                j += 1
            if j < n and indent_of(lines[j]) > indent_of(line):
                end = block_end(j, indent_of(line))
                builder.add("```")
                builder.add(_dedent(lines[j:end]))
                builder.add("```")
                i = end
                continue
            i += 1
            continue

        # Doctest blocks
        if stripped.startswith(">>>"):
            j = i
            while j < n and lines[j].strip():
                j += 1
            builder.add("```python")
            builder.add(_dedent(lines[i:j]))
            builder.add("```")
            i = j
            continue

        builder.add(clean_inline(line) if stripped else "")
        i += 1

    return ParsedDocument(title=title, sections=builder.finish())


def _dedent(lines: list[str]) -> str:
    content = [ln for ln in lines if ln.strip()]
    if not content:
        return ""
    pad = min(len(ln) - len(ln.lstrip(" ")) for ln in content)
    return "\n".join(ln[pad:] if len(ln) >= pad else ln.strip() for ln in lines).strip("\n")


# --------------------------------------------------------------------------- Jupyter notebooks


def parse_notebook(text: str, *, fallback_title: str) -> ParsedDocument:
    nb = json.loads(text)
    parts: list[str] = []
    for cell in nb.get("cells", []):
        src = cell.get("source", "")
        src = "".join(src) if isinstance(src, list) else src
        if not src.strip():
            continue
        if cell.get("cell_type") == "markdown":
            if re.search(r"(?i)^#+\s*copyright|licensed under the apache license", src):
                continue
            parts.append(src)
        elif cell.get("cell_type") == "code":
            if "@title Licensed" in src or "#@title Copyright" in src:
                continue
            parts.append("```python\n" + src.rstrip("\n") + "\n```")
    return parse_markdown("\n\n".join(parts), fallback_title=fallback_title)


# --------------------------------------------------------------------------- sphinx-gallery scripts

_GALLERY_SEP = re.compile(r"^\s*(#{20,}|# %%.*)\s*$")


def parse_sphinx_gallery(text: str, *, fallback_title: str) -> ParsedDocument:
    """Docstring + '#####'/'# %%' separated comment blocks are reST; the rest is code."""
    text = text.replace("\r\n", "\n")
    rst_parts: list[str] = []
    doc = re.match(r'^\s*(?:#[^\n]*\n)*\s*(?:r?"""(.*?)"""|r?\'\'\'(.*?)\'\'\')', text, re.S)
    rest = text
    if doc:
        rst_parts.append(doc.group(1) or doc.group(2) or "")
        rest = text[doc.end() :]

    code: list[str] = []
    lines = rest.split("\n")
    i = 0

    def flush_code() -> None:
        snippet = "\n".join(code).strip("\n")
        if snippet.strip():
            rst_parts.append(
                ".. code-block:: python\n\n" + "\n".join("   " + ln for ln in snippet.split("\n"))
            )
        code.clear()

    while i < len(lines):
        if _GALLERY_SEP.match(lines[i]):
            flush_code()
            i += 1
            comment: list[str] = []
            while i < len(lines) and lines[i].lstrip().startswith("#"):
                comment.append(re.sub(r"^\s*# ?", "", lines[i]))
                i += 1
            rst_parts.append("\n".join(comment))
            continue
        code.append(lines[i])
        i += 1
    flush_code()
    return parse_rst("\n\n".join(rst_parts), fallback_title=fallback_title)


# --------------------------------------------------------------------------- dispatch


def parse_file(
    path: Path, *, rel_path: str, include_resolver: Callable[[str], str | None] | None = None
) -> ParsedDocument | None:
    fallback = Path(rel_path).stem.replace("_", " ").replace("-", " ").strip().capitalize()
    text = path.read_text(encoding="utf-8", errors="replace")
    suffix = path.suffix.lower()
    if suffix in (".md", ".mdx"):
        return parse_markdown(text, fallback_title=fallback, include_resolver=include_resolver)
    if suffix == ".rst":
        return parse_rst(text, fallback_title=fallback)
    if suffix == ".ipynb":
        return parse_notebook(text, fallback_title=fallback)
    if suffix == ".py":
        return parse_sphinx_gallery(text, fallback_title=fallback)
    return None
