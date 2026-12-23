"""Report → document blocks → PDF (WeasyPrint) and DOCX (python-docx).

One deterministic block list is built from a stored report: the agent's prose with numbered
citations, tables and figures generated from the statistics, the reference list rendered from
paper metadata, and a reproducibility appendix. Both formats render the same blocks, so the PDF and
the DOCX say exactly the same thing. Nothing here calls a model.
"""

import base64
import html
import io
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from app.agents.report import SECTIONS
from app.reports.references import number_citations

BlockKind = Literal["title", "meta", "heading", "paragraph", "table", "figure", "reference", "note"]

SERIES = ["#5360de", "#dd4c62", "#00a6ae"]  # validated categorical order (control first)


@dataclass
class Block:
    kind: BlockKind
    text: str = ""
    level: int = 1
    rows: list[list[str]] = field(default_factory=list)
    image: bytes | None = None
    caption: str = ""


def _fmt(v: Any) -> str:
    if v is None:
        return "–"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        a = abs(v)
        if a == 0:
            return "0"
        if a < 0.0001:
            return f"{v:.1e}"
        if a >= 100:
            return f"{v:.1f}"
        return f"{v:.4g}"
    return str(v)


def _p(v: Any) -> str:
    if v is None:
        return "–"
    return "< 0.0001" if v < 0.0001 else f"{v:.2g}"


def figure_png(statistics: dict[str, Any], metric: str) -> bytes:
    """Mean and 95% CI per condition for one metric (matplotlib, Agg; deterministic)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    order = [statistics["control"], *statistics["treatments"]]
    rows = [
        d for c in order for d in statistics["descriptives"] if d["condition"] == c and d["metric"] == metric
    ]
    fig, ax = plt.subplots(figsize=(6.0, 0.55 * len(rows) + 0.9), dpi=200)
    for i, d in enumerate(rows):
        y = len(rows) - 1 - i
        color = SERIES[i % len(SERIES)]
        if d.get("ci95_low") is not None and d.get("ci95_high") is not None:
            ax.plot([d["ci95_low"], d["ci95_high"]], [y, y], color=color, linewidth=2, solid_capstyle="round")
            for x in (d["ci95_low"], d["ci95_high"]):
                ax.plot([x, x], [y - 0.12, y + 0.12], color=color, linewidth=2)
        if d.get("mean") is not None:
            ax.plot(
                [d["mean"]], [y], "o", color=color, markersize=7, markeredgecolor="white", markeredgewidth=1.5
            )
    ax.set_yticks(range(len(rows)), [d["condition"] for d in reversed(rows)], fontsize=9)
    ax.set_ylim(-0.6, len(rows) - 0.4)
    ax.tick_params(axis="x", labelsize=8, colors="#52514e")
    ax.grid(axis="x", color="#e5e4e0", linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color("#c3c2b7")
    unit = rows[0]["unit"] if rows else "seed"
    ax.set_xlabel(
        f"{metric} — mean and 95% CI over {'items' if unit == 'item' else 'seeds'}",
        fontsize=8,
        color="#52514e",
    )
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", metadata={"Software": None})
    plt.close(fig)
    return buf.getvalue()


def build_blocks(report: dict[str, Any], *, with_figures: bool = True) -> list[Block]:
    """`report` = {content, references_list, context, version, status, created_at, project_title}."""
    content, ctx = report["content"], report["context"]
    numbers = {r["key"]: r["number"] for r in report["references_list"]}
    stats = ctx["analysis"]["statistics"]
    created = report.get("created_at")
    when = created.strftime("%d %B %Y") if isinstance(created, datetime) else str(created or "")[:10]
    status = {
        "approved": "Approved by the researcher",
        "pending_approval": "Draft awaiting the researcher's final review",
    }
    blocks: list[Block] = [
        Block("title", content["title"]),
        Block(
            "meta",
            f"{report.get('project_title') or ''} · Report v{report['version']} · {when} · "
            f"{status.get(report.get('status', ''), str(report.get('status', '')).replace('_', ' ').capitalize())}",
        ),
    ]
    figure_no = 0
    for name, label in SECTIONS:
        blocks.append(Block("heading", label, level=2))
        for para in [p.strip() for p in (content.get(name) or "").split("\n\n") if p.strip()]:
            blocks.append(Block("paragraph", number_citations(para, numbers)))
        if name == "results":
            comp_rows = [
                [
                    "Metric",
                    "Comparison",
                    "Control",
                    "Treatment",
                    "Δ (95% CI)",
                    "Test (n)",
                    "Adjusted p",
                    "Significant",
                ]
            ]
            for c in stats["comparisons"]:
                ci = (
                    f" ({_fmt(c['difference_ci95_low'])}, {_fmt(c['difference_ci95_high'])})"
                    if c.get("difference_ci95_low") is not None
                    else ""
                )
                comp_rows.append(
                    [
                        c["metric"],
                        f"{c['treatment']} vs {c['control']}",
                        _fmt(c["control_mean"]),
                        _fmt(c["treatment_mean"]),
                        _fmt(c["mean_difference"]) + ci,
                        f"{c.get('test') or 'no test'} ({c['n']} {'items' if c['unit'] == 'item' else 'seeds'})",
                        _p(c.get("p_adjusted")),
                        "yes" if c.get("significant") else "no",
                    ]
                )
            blocks.append(
                Block(
                    "table",
                    rows=comp_rows,
                    caption=f"Table 1. Every treatment against the control. {stats.get('correction', 'Holm')}-adjusted "
                    f"p-values; significant means adjusted p < {stats.get('alpha')}.",
                )
            )
            desc_rows = [["Condition", "Metric", "n", "Mean", "SD", "95% CI"]]
            for d in stats["descriptives"]:
                desc_rows.append(
                    [
                        d["condition"],
                        d["metric"],
                        f"{d['n']} {'items' if d['unit'] == 'item' else 'seeds'}",
                        _fmt(d.get("mean")),
                        _fmt(d.get("sd")),
                        f"{_fmt(d.get('ci95_low'))} to {_fmt(d.get('ci95_high'))}",
                    ]
                )
            blocks.append(
                Block("table", rows=desc_rows, caption="Table 2. Descriptive statistics per condition.")
            )
            if with_figures:
                for metric in stats["metrics"]:
                    figure_no += 1
                    blocks.append(
                        Block(
                            "figure",
                            image=figure_png(stats, metric),
                            caption=f"Figure {figure_no}. {metric}: mean and 95% confidence interval per condition.",
                        )
                    )
            for w in stats.get("warnings", []):
                blocks.append(Block("note", f"Statistical warning: {w}"))
    blocks.append(Block("heading", "References", level=2))
    if not report["references_list"]:
        blocks.append(Block("paragraph", "No papers are cited."))
    for r in report["references_list"]:
        blocks.append(Block("reference", f"[{r['number']}] {r['text']}"))

    blocks.append(Block("heading", "Appendix A. Reproducibility and provenance", level=2))
    design = ctx["design"]
    prov = [
        ["Item", "Value"],
        ["Research question", ctx.get("question", "")],
        ["Literature", f"{len(ctx['papers'])} verified papers from {', '.join(ctx['databases']) or '—'}"],
        ["Experiment design", f"v{ctx.get('design_version')}: {design.get('title', '')}"],
        ["Datasets", ", ".join(d.get("dataset_id", "") for d in design.get("datasets", []))],
        ["Seeds", ", ".join(str(s) for s in (design.get("budget") or {}).get("seeds", []))],
        [
            "Experiment code",
            f"v{ctx['code']['version']} ({ctx['code']['entrypoint']}), approved by the researcher",
        ],
        [
            "Execution",
            f"{ctx['execution']['provider']} sandbox, network off, "
            f"{_fmt((ctx['execution'].get('duration_ms') or 0) / 1000)} s of a {ctx['execution']['timeout_s']} s limit",
        ],
        ["Results analysis", f"v{ctx['analysis']['version']}, statistics computed by the platform"],
        ["Workflow seed", str(ctx.get("run_seed") if ctx.get("run_seed") is not None else "—")],
        ["Report model", str(report.get("model") or "—")],
    ]
    for doc in ctx["code"].get("documentation", []):
        prov.append(
            ["Documentation consulted", f"{doc.get('source')}: {doc.get('section')} ({doc.get('url')})"]
        )
    blocks.append(
        Block("table", rows=prov, caption="Every value above is read from the stored research record.")
    )
    blocks.append(
        Block(
            "note",
            "Generated by ResearchOS. References are rendered from verified paper metadata and numbers are checked "
            "against the research record (REP-002). "
            + (
                "The researcher approved this report at the final review."
                if report.get("status") == "approved"
                else "This version has not been approved at the final review."
            ),
        )
    )
    return blocks


# ----------------------------------------------------------------------------- HTML / PDF

_CSS = """
@page { size: A4; margin: 22mm 20mm 22mm 20mm;
        @bottom-center { content: counter(page) " / " counter(pages); font: 8pt sans-serif; color: #888; } }
body { font-family: "Source Serif 4", "Source Serif Pro", Georgia, "Times New Roman", serif; font-size: 10.5pt;
       line-height: 1.45; color: #1b1b1a; }
h1 { font-size: 19pt; line-height: 1.2; margin: 0 0 4pt; }
h2 { font-size: 12.5pt; margin: 16pt 0 5pt; font-family: Helvetica, Arial, sans-serif; }
.meta { font: 8.5pt Helvetica, Arial, sans-serif; color: #666; margin-bottom: 14pt; }
p { margin: 0 0 7pt; text-align: justify; hyphens: auto; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 2pt; font: 7.6pt Helvetica, Arial, sans-serif; }
th, td { border-bottom: 0.5pt solid #ccc; padding: 2.5pt 4pt; text-align: left; vertical-align: top; }
th { border-bottom: 0.8pt solid #888; }
.caption { font: 8pt Helvetica, Arial, sans-serif; color: #555; margin: 2pt 0 10pt; }
figure { margin: 8pt 0; page-break-inside: avoid; } figure img { width: 100%; }
.ref { padding-left: 2.2em; text-indent: -2.2em; font-size: 9pt; margin-bottom: 4pt; text-align: left; word-wrap: break-word; }
.note { font: 8pt Helvetica, Arial, sans-serif; color: #666; }
"""


def render_html(blocks: list[Block]) -> str:
    out = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><style>",
        _CSS,
        "</style></head><body>",
    ]
    e = html.escape
    for b in blocks:
        if b.kind == "title":
            out.append(f"<h1>{e(b.text)}</h1>")
        elif b.kind == "meta":
            out.append(f"<div class='meta'>{e(b.text)}</div>")
        elif b.kind == "heading":
            out.append(f"<h{b.level}>{e(b.text)}</h{b.level}>")
        elif b.kind == "paragraph":
            out.append(f"<p>{e(b.text)}</p>")
        elif b.kind == "reference":
            out.append(f"<p class='ref'>{e(b.text)}</p>")
        elif b.kind == "note":
            out.append(f"<p class='note'>{e(b.text)}</p>")
        elif b.kind == "table":
            head, *body = b.rows
            out.append(
                "<table><thead><tr>" + "".join(f"<th>{e(c)}</th>" for c in head) + "</tr></thead><tbody>"
            )
            out += ["<tr>" + "".join(f"<td>{e(c)}</td>" for c in r) + "</tr>" for r in body]
            out.append(f"</tbody></table><div class='caption'>{e(b.caption)}</div>")
        elif b.kind == "figure" and b.image:
            data = base64.b64encode(b.image).decode()
            out.append(
                f"<figure><img alt='{e(b.caption)}' src='data:image/png;base64,{data}'>"
                f"<div class='caption'>{e(b.caption)}</div></figure>"
            )
    out.append("</body></html>")
    return "".join(out)


def _weasyprint() -> Any:
    # Homebrew's pango/gobject are not on the default search path on macOS; ctypes reads this
    # variable at lookup time, so setting it here is enough (no effect on Linux).
    if sys.platform == "darwin":
        extra = os.environ.get("WEASYPRINT_LIB_DIR", "/opt/homebrew/lib")
        current = os.environ.get("DYLD_FALLBACK_LIBRARY_PATH", "")
        if extra not in current.split(":"):
            os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = ":".join(x for x in (current, extra) if x)
    import weasyprint  # type: ignore[import-untyped]

    return weasyprint


def render_pdf(blocks: list[Block]) -> bytes:
    pdf: bytes = _weasyprint().HTML(string=render_html(blocks)).write_pdf()
    return pdf


# ----------------------------------------------------------------------------- DOCX


def render_docx(blocks: list[Block]) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt, RGBColor

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Georgia"
    normal.font.size = Pt(10.5)
    for b in blocks:
        if b.kind == "title":
            doc.add_heading(b.text, level=0)
        elif b.kind == "meta":
            run = doc.add_paragraph().add_run(b.text)
            run.font.size = Pt(8.5)
            run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
        elif b.kind == "heading":
            doc.add_heading(b.text, level=1 if b.level <= 2 else 2)
        elif b.kind == "paragraph":
            p = doc.add_paragraph(b.text)
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        elif b.kind == "reference":
            p = doc.add_paragraph(b.text)
            p.paragraph_format.left_indent = Inches(0.3)
            p.paragraph_format.first_line_indent = Inches(-0.3)
            for r in p.runs:
                r.font.size = Pt(9)
        elif b.kind == "note":
            run = doc.add_paragraph().add_run(b.text)
            run.font.size = Pt(8)
            run.italic = True
        elif b.kind == "table":
            head, *body = b.rows
            table = doc.add_table(rows=1, cols=len(head))
            table.style = "Light List"
            for i, c in enumerate(head):
                table.rows[0].cells[i].text = c
            for values in body:
                cells = table.add_row().cells
                for i, c in enumerate(values):
                    cells[i].text = c
            for row in table.rows:
                for cell in row.cells:
                    for p in cell.paragraphs:
                        for r in p.runs:
                            r.font.size = Pt(7.5)
            cap = doc.add_paragraph().add_run(b.caption)
            cap.font.size = Pt(8)
            cap.italic = True
        elif b.kind == "figure" and b.image:
            doc.add_picture(io.BytesIO(b.image), width=Inches(6.0))
            cap = doc.add_paragraph().add_run(b.caption)
            cap.font.size = Pt(8)
            cap.italic = True
    doc.core_properties.author = "ResearchOS"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
