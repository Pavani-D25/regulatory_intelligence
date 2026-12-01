"""The report PDFs as Word files: the same story (the list of reportlab flowables regsummary.py / catsummary.py build
with pdfkit.Kit) written with python-docx. Kit.build() hands its story here while output("docx") is active, so every
report has a Word version without a second copy of its content code.

Mapping: Kit paragraph styles -> Word styles (title -> Title, h -> Heading 1, sub2 -> Heading 2, bullet -> List
Bullet, p -> Normal, sub / note -> small grey text); Kit tables -> Word tables with a navy header row and banded rows;
PageBreak -> page break; spacers and conditional page breaks -> nothing (Word paginates itself).
"""

from __future__ import annotations

import html
import io
import re
from contextlib import contextmanager
from contextvars import ContextVar

_OUTPUT: ContextVar[str] = ContextVar("report_output", default="pdf")
DOCX_MEDIA = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

NAVY, ACCENT, MUTED, BAND = "13233F", "A84E14", "5A6578", "F3F1EB"


@contextmanager
def output(fmt: str):
    """Reports built inside this block come out as `fmt` ('pdf' or 'docx')."""
    token = _OUTPUT.set(fmt)
    try:
        yield
    finally:
        _OUTPUT.reset(token)


def current() -> str:
    return _OUTPUT.get()


def _runs(par, markup: str, size: float | None = None, color: str | None = None, bold: bool = False) -> None:
    """A reportlab paragraph's mini-markup (<b>, <br/>, <font>, escaped entities) as Word runs."""
    from docx.shared import Pt, RGBColor

    is_bold = bold
    for part in re.split(r"(<[^>]+>)", markup or ""):
        if not part:
            continue
        tag = part.lower()
        if tag.startswith("<b") and not tag.startswith("<br"):
            is_bold = True
        elif tag.startswith("</b"):
            is_bold = bold
        elif tag.startswith("<br"):
            par.add_run().add_break()
        elif part.startswith("<"):
            continue  # <font>, <i>, ...: the text stays, the styling is Word's
        else:
            run = par.add_run(html.unescape(part))
            run.bold = is_bold or None
            if size:
                run.font.size = Pt(size)
            if color:
                run.font.color.rgb = RGBColor.from_string(color)


def _shade(cell, hex_fill: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tc_pr.append(shd)


def _cell_markup(v) -> str:
    """A table cell: a Paragraph (its markup), a plain value, or a list of flowables."""
    if hasattr(v, "text") and hasattr(v, "style"):
        return v.text
    if isinstance(v, (list, tuple)):
        return "<br/>".join(_cell_markup(x) for x in v)
    return html.escape("" if v is None else str(v))


def _table(doc, t) -> None:
    from docx.shared import Pt

    rows = getattr(t, "_cellvalues", None) or []
    if not rows:
        return
    ncols = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=ncols)
    table.style = "Table Grid"
    for i, r in enumerate(rows):
        for j in range(ncols):
            cell = table.cell(i, j)
            cell.text = ""
            par = cell.paragraphs[0]
            v = r[j] if j < len(r) else ""
            if i == 0:
                _runs(par, _cell_markup(v), size=8.5, color="FFFFFF", bold=True)
                _shade(cell, NAVY)
            else:
                style = getattr(getattr(v, "style", None), "name", "")
                _runs(par, _cell_markup(v), size=8.5, bold=style == "cb")
                if i % 2 == 0:
                    _shade(cell, BAND)
            par.paragraph_format.space_after = Pt(0)


def story_to_docx(story: list, title: str, footer: str) -> bytes:
    from docx import Document
    from docx.enum.text import WD_BREAK
    from docx.shared import Mm, Pt, RGBColor

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)  # A4, like the PDF
    sec.left_margin = sec.right_margin = Mm(18)
    sec.top_margin, sec.bottom_margin = Mm(16), Mm(18)
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Calibri", Pt(10)
    for name, color in (("Title", NAVY), ("Heading 1", ACCENT), ("Heading 2", NAVY)):
        doc.styles[name].font.color.rgb = RGBColor.from_string(color)
    doc.core_properties.title, doc.core_properties.author = title, "RegTrack"
    foot = sec.footer.paragraphs[0]
    _runs(foot, html.escape(footer), size=7.5, color=MUTED)

    def walk(items):
        for f in items:
            kind = type(f).__name__
            if kind == "Paragraph":
                style = f.style.name
                if style == "t":
                    par = doc.add_paragraph(style="Title")
                    _runs(par, f.text)
                elif style == "h":
                    par = doc.add_paragraph(style="Heading 1")
                    _runs(par, f.text)
                elif style == "s2":
                    par = doc.add_paragraph(style="Heading 2")
                    _runs(par, f.text)
                elif style == "bl":
                    par = doc.add_paragraph(style="List Bullet")
                    _runs(par, re.sub(r"^\s*(?:•|&bull;|-)\s*", "", f.text), size=9.5)
                elif style in ("s", "n"):
                    par = doc.add_paragraph()
                    _runs(par, f.text, size=9 if style == "s" else 8, color=MUTED)
                else:
                    par = doc.add_paragraph()
                    _runs(par, f.text)
            elif kind in ("Table", "LongTable"):
                _table(doc, f)
                doc.add_paragraph()
            elif kind == "PageBreak":
                doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
            elif hasattr(f, "_content"):  # KeepTogether and friends: their flowables
                walk(f._content)
            # Spacer, CondPageBreak, ...: nothing in Word

    walk(story)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
