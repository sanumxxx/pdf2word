"""detect running headers/footers in a pdf and restore them in word."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from pdf2word.figures import parse_page_range

_PAGE_NUM = re.compile(r"^\d{1,4}$")
_MARKUP = re.compile(r"[*_`#\[\]()>]+")


@dataclass
class RunningMatter:
    even_title: str = ""
    odd_title: str = ""
    footer_even: str = ""
    footer_odd: str = ""
    page_start: int | None = None
    strip_norms: set[str] = field(default_factory=set)

    def __bool__(self) -> bool:
        return bool(self.even_title or self.odd_title or self.footer_even or self.footer_odd)


def detect_running(pdf_path: Path, page_range: str | None = None) -> RunningMatter:
    import fitz

    even_titles: list[str] = []
    odd_titles: list[str] = []
    even_footers: list[str] = []
    odd_footers: list[str] = []
    page_numbers: list[int] = []
    norms: set[str] = set()

    with fitz.open(str(pdf_path)) as doc:
        pages = parse_page_range(page_range, len(doc))
        for page_no in pages:
            page = doc[page_no]
            header = _band_parts(page, top=True)
            footer = _band_parts(page, top=False)
            if header:
                left, right = header
                _remember(norms, left, right)
                if _PAGE_NUM.match(left):
                    even_titles.append(right)
                    page_numbers.append(int(left))
                elif _PAGE_NUM.match(right):
                    odd_titles.append(left)
                    page_numbers.append(int(right))
                elif left or right:
                    title = " ".join(p for p in (left, right) if p and not _PAGE_NUM.match(p))
                    if title:
                        even_titles.append(title)
                        odd_titles.append(title)
            if footer:
                left, right = footer
                _remember(norms, left, right)
                text = " ".join(p for p in (left, right) if p)
                if text:
                    if header and _PAGE_NUM.match(header[0]):
                        even_footers.append(text)
                    else:
                        odd_footers.append(text)

    return RunningMatter(
        even_title=_most_common(even_titles) or _most_common(odd_titles),
        odd_title=_most_common(odd_titles) or _most_common(even_titles),
        footer_even=_most_common(even_footers),
        footer_odd=_most_common(odd_footers),
        page_start=min(page_numbers) if page_numbers else None,
        strip_norms=norms,
    )


def strip_running(md: str, running: RunningMatter) -> str:
    if not running.strip_norms:
        return md
    out = []
    for line in md.split("\n"):
        if _norm(line) in running.strip_norms:
            continue
        if _norm(re.sub(r"^#+\s*", "", line)) in running.strip_norms:
            continue
        out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out))


def apply_running(docx_path: Path, running: RunningMatter, style) -> None:
    if not running:
        return
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, Twips

    doc = Document(str(docx_path))
    doc.settings.odd_and_even_pages_header_footer = True
    section = doc.sections[0]
    if running.page_start:
        _set_page_start(section, running.page_start)

    page_w = section.page_width.pt if section.page_width else 612
    left = section.left_margin.pt if section.left_margin else 72
    right = section.right_margin.pt if section.right_margin else 72
    tab = Twips(int(round((page_w - left - right) * 20)))

    header_pt = max(style.body_pt - 3, 10)
    footer_pt = max(style.body_pt - 6, 8)

    _fill_spread(
        section.even_page_header.paragraphs[0],
        left_page=True,
        title=running.even_title,
        font=style.font,
        size=header_pt,
        tab=tab,
    )
    _fill_spread(
        section.header.paragraphs[0],
        left_page=False,
        title=running.odd_title or running.even_title,
        font=style.font,
        size=header_pt,
        tab=tab,
    )

    if running.footer_even:
        _fill_footer(
            section.even_page_footer.paragraphs[0],
            running.footer_even,
            style.font,
            footer_pt,
            WD_ALIGN_PARAGRAPH.LEFT,
        )
    if running.footer_odd or running.footer_even:
        _fill_footer(
            section.footer.paragraphs[0],
            running.footer_odd or running.footer_even,
            style.font,
            footer_pt,
            WD_ALIGN_PARAGRAPH.RIGHT,
        )

    section.header_distance = Pt(36)
    section.footer_distance = Pt(28)
    doc.save(str(docx_path))


def _band_parts(page, top: bool) -> tuple[str, str] | None:
    height = page.rect.height
    width = page.rect.width
    if top:
        y_cut = min(78.0, height * 0.12)
    else:
        y_cut = max(height - 42.0, height * 0.92)

    left_parts: list[str] = []
    right_parts: list[str] = []
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        y0, y1 = block["bbox"][1], block["bbox"][3]
        if top and y1 > y_cut and y0 > 70:
            continue
        if not top and y0 < y_cut:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = span["text"].strip()
                if not text:
                    continue
                mid = (span["bbox"][0] + span["bbox"][2]) / 2
                if mid < width * 0.5:
                    left_parts.append(text)
                else:
                    right_parts.append(text)
    left = _join(left_parts)
    right = _join(right_parts)
    if not left and not right:
        return None
    return left, right


def _join(parts: list[str]) -> str:
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def _remember(norms: set[str], left: str, right: str) -> None:
    pieces = [p for p in (left, right) if p]
    if not pieces:
        return
    norms.add(_norm("".join(pieces)))
    norms.add(_norm(" ".join(pieces)))


def _norm(text: str) -> str:
    text = _MARKUP.sub("", text)
    return re.sub(r"\s+", "", text).lower()


def _most_common(items: list[str]) -> str:
    items = [i for i in items if i]
    if not items:
        return ""
    return Counter(items).most_common(1)[0][0]


def _set_page_start(section, start: int) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    sect_pr = section._sectPr
    node = sect_pr.find(qn("w:pgNumType"))
    if node is None:
        node = OxmlElement("w:pgNumType")
        sect_pr.append(node)
    node.set(qn("w:start"), str(start))


def _add_page_field(paragraph) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    def run_with(child) -> None:
        run = paragraph.add_run()
        run._r.append(child)

    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    run_with(begin)

    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    run_with(instr)

    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run_with(end)


def _fill_spread(paragraph, left_page: bool, title: str, font: str, size: int, tab) -> None:
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.shared import Pt

    paragraph.text = ""
    paragraph.paragraph_format.tab_stops.add_tab_stop(tab, WD_TAB_ALIGNMENT.RIGHT)
    if left_page:
        _add_page_field(paragraph)
        paragraph.add_run("\t")
        run = paragraph.add_run(title)
        run.italic = True
    else:
        run = paragraph.add_run(title)
        run.italic = True
        paragraph.add_run("\t")
        _add_page_field(paragraph)
    for run in paragraph.runs:
        run.font.name = font
        run.font.size = Pt(size)


def _fill_footer(paragraph, text: str, font: str, size: int, align) -> None:
    from docx.shared import Pt

    paragraph.text = ""
    paragraph.alignment = align
    run = paragraph.add_run(text)
    run.font.name = font
    run.font.size = Pt(size)
    run.italic = True
