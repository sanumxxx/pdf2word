"""restore cover, toc, preface and footnotes from the pdf text layer."""

import re
from itertools import groupby
from pathlib import Path

from pdf2word.settings import (
    BODY_HEADING,
    CHAPTER_START,
    TOC_TITLES,
    Style,
    is_header_junk,
)

_TOC_ENTRY_RE = re.compile(r"^(.*?)\s*[.…]{3,}\s*(\d+)\s*$")


def detect_front_pages(pdf_path: Path, limit: int = 12) -> int:
    # pages before the first numbered section
    import fitz

    doc = fitz.open(str(pdf_path))
    try:
        for pno in range(min(limit, len(doc))):
            for b in doc[pno].get_text("dict")["blocks"]:
                for ln in b.get("lines", []):
                    spans = [s for s in ln["spans"] if s["text"].strip()]
                    if not spans:
                        continue
                    big = max(spans, key=lambda s: len(s["text"]))
                    text = "".join(s["text"] for s in spans).strip()
                    if (
                        big["size"] >= 15
                        and "Bold" in big["font"]
                        and CHAPTER_START.match(text)
                    ):
                        return pno
        return 0
    finally:
        doc.close()


def _extract_visual_lines(page, left: float, right: float) -> list[dict]:
    # group pdf spans into visual lines by baseline
    height = page.rect.height
    raw: list[dict] = []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            for s in ln["spans"]:
                t = s["text"].strip()
                if not t or is_header_junk(t):
                    continue
                raw.append(dict(
                    text=s["text"],
                    size=round(s["size"], 1),
                    bold="Bold" in s["font"],
                    italic="Italic" in s["font"],
                    superscript=bool(s.get("flags", 0) & 1),
                    x0=s["bbox"][0], x1=s["bbox"][2],
                    y0=s["bbox"][1], y1=s["bbox"][3],
                    baseline=s["bbox"][3],
                ))
    if not raw:
        return []
    raw.sort(key=lambda s: (s["baseline"], s["x0"]))

    groups: list[list[dict]] = []
    cur_group: list[dict] = [raw[0]]
    for s in raw[1:]:
        ref = cur_group[-1]
        tol = max(ref["size"], s["size"]) * 0.55
        if abs(s["baseline"] - ref["baseline"]) <= tol:
            cur_group.append(s)
        else:
            groups.append(cur_group)
            cur_group = [s]
    groups.append(cur_group)

    col_w = right - left
    visual: list[dict] = []
    for g in groups:
        sup_spans = [s for s in g if s["superscript"] and s["text"].strip().isdigit()]
        reg_spans = [s for s in g if not (s["superscript"] and s["text"].strip().isdigit())]
        fn_refs = sorted({int(s["text"].strip()) for s in sup_spans})

        work_spans = reg_spans if reg_spans else g
        dominant = max(work_spans, key=lambda s: len(s["text"].strip()))
        text = " ".join(s["text"].strip() for s in sorted(work_spans, key=lambda s: s["x0"]))
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        x0 = min(s["x0"] for s in work_spans)
        x1 = max(s["x1"] for s in work_spans)
        y0 = min(s["y0"] for s in work_spans)
        y1 = max(s["y1"] for s in work_spans)

        center = (x0 + x1) / 2
        page_cx = left + col_w / 2
        lg, rg = x0 - left, right - x1
        text_width = x1 - x0
        if abs(center - page_cx) < 0.08 * col_w and lg > 10 and text_width < 0.85 * col_w:
            align = "center"
        elif rg < 15 and lg > 0.3 * col_w:
            align = "right"
        elif x0 < left + 15 and x1 > right - 60:
            align = "justify"
        else:
            align = "left"

        is_fn_line = dominant["size"] <= 10.5 and y0 > height * 0.68

        visual.append(dict(
            text=text,
            size=dominant["size"],
            bold=dominant["bold"],
            italic=dominant["italic"],
            align=align,
            indent=(align == "left") and (x0 > left + 30),
            x0=x0, x1=x1, y0=y0, y1=y1,
            footnote_refs=fn_refs,
            footnote_line=is_fn_line,
        ))
    return visual


def _visual_lines_to_paras(lines: list[dict], right: float) -> list[dict]:
    paras: list[dict] = []
    cur: dict | None = None
    prev_line: dict | None = None

    for line in lines:
        same_style = (
            prev_line is not None
            and abs(prev_line["size"] - line["size"]) < 0.6
            and prev_line["bold"] == line["bold"]
            and prev_line["italic"] == line["italic"]
        )
        prev_full = prev_line is not None and prev_line["x1"] > (right - 60)
        is_center = line["align"] == "center"
        prev_is_center = cur is not None and cur["align"] == "center"
        cur_is_toc = cur is not None and bool(
            _TOC_ENTRY_RE.match(cur.get("text", "").strip())
        )
        can_merge = (
            cur is not None and same_style and not line["indent"]
            and not is_center and not prev_is_center
            and prev_full
            and not cur_is_toc
        )

        if can_merge:
            cur["text"] += " " + line["text"]
            cur["y1"] = line["y1"]
            cur["x1"] = max(cur["x1"], line["x1"])
            cur["multiline"] = True
            cur["footnote_refs"] = sorted(
                set(cur.get("footnote_refs", [])) | set(line.get("footnote_refs", []))
            )
        else:
            if cur:
                if cur.get("multiline") and cur["align"] == "left":
                    cur["align"] = "justify"
                paras.append(cur)
            cur = dict(**line, multiline=False)
            cur.setdefault("footnote_refs", [])

        prev_line = line

    if cur:
        if cur.get("multiline") and cur["align"] == "left":
            cur["align"] = "justify"
        paras.append(cur)

    return paras


def extract_front_matter(pdf_path: Path, n_pages: int) -> list[dict]:
    import fitz

    doc = fitz.open(str(pdf_path))
    result: list[dict] = []
    try:
        for pno in range(min(n_pages, len(doc))):
            page = doc[pno]
            width = page.rect.width
            height = page.rect.height
            left, right = 70.0, width - 70.0
            vlines = _extract_visual_lines(page, left, right)

            # drop lone page numbers in header/footer
            vlines = [
                line for line in vlines
                if not (
                    re.fullmatch(r"\d{1,3}", line["text"])
                    and line["size"] <= 13
                    and (line["y0"] < 100 or line["y0"] > height * 0.90)
                )
            ]

            fn_lines = [line for line in vlines if line.get("footnote_line")]
            main_lines = [line for line in vlines if not line.get("footnote_line")]

            footnotes_on_page: dict[int, str] = {}
            if fn_lines:
                fn_sorted = sorted(fn_lines, key=lambda x: (x["y0"], x["x0"]))
                cur_id: int | None = None
                parts: list[str] = []
                for fl in fn_sorted:
                    t = fl["text"].strip()
                    if fl["size"] < 8 and t.isdigit() and cur_id is None:
                        cur_id = int(t)
                    else:
                        parts.append(t)
                if cur_id is None:
                    cur_id = 1
                if parts:
                    footnotes_on_page[cur_id] = " ".join(parts)

            is_toc_page = any(line["text"].strip().lower() in TOC_TITLES for line in main_lines)
            paras = _visual_lines_to_paras(main_lines, right)

            for p in paras:
                p["page"] = pno
                p["page_height"] = height
                p["kind"] = "text"
                p.setdefault("footnote_refs", [])
                for vl in main_lines:
                    if vl.get("footnote_refs") and abs(vl["y0"] - p["y0"]) < 20:
                        p["footnote_refs"] = vl["footnote_refs"]
                        break
                p["is_toc_entry"] = (
                    is_toc_page and bool(_TOC_ENTRY_RE.match(p["text"].strip()))
                )

            result.extend(paras)

            for fn_id, fn_text in footnotes_on_page.items():
                result.append(dict(
                    kind="footnote",
                    footnote_id=fn_id,
                    text=fn_text,
                    page=pno,
                    page_height=height,
                    size=10.0,
                    bold=False, italic=False,
                    align="left",
                    indent=False,
                    x0=left, x1=right, y0=height * 0.99, y1=height,
                    footnote_refs=[],
                    is_toc_entry=False,
                ))
    finally:
        doc.close()
    return result


def _style_run(run, size: float, style: Style, *, bold=None, italic=None, superscript=False) -> None:
    from docx.shared import Pt, RGBColor

    run.font.name = style.font
    run.font.size = Pt(size)
    run.font.color.rgb = RGBColor(0, 0, 0)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    if superscript:
        run.font.superscript = True


def _add_superscript_run(para, text: str, style: Style, font_size: float = 9.0) -> None:
    _style_run(para.add_run(text), font_size, style, superscript=True)


def _apply_toc_tab(para, tab_pos_twips: int) -> None:
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsmap

    tab_xml = (
        f'<w:tabs xmlns:w="{nsmap["w"]}">'
        f'<w:tab w:val="right" w:leader="dot" w:pos="{tab_pos_twips}"/>'
        "</w:tabs>"
    )
    pPr = para._p.get_or_add_pPr()
    pPr.append(parse_xml(tab_xml))


def _compute_gap_scale(
    page_paras: list[dict],
    word_top_margin: float,
    word_content_ht: float,
) -> float:
    # shrink vertical gaps so the page fits word's content box
    if not page_paras:
        return 1.0

    word_line_factor = 1.2
    text_ht_word = sum(p["size"] * word_line_factor for p in page_paras)
    first_gap = max(0.0, page_paras[0]["y0"] - word_top_margin)
    inter_gaps = sum(
        max(0.0, page_paras[i]["y0"] - page_paras[i - 1]["y1"])
        for i in range(1, len(page_paras))
    )
    total_gaps = first_gap + inter_gaps
    effective_ht = word_content_ht - 50
    total_word = text_ht_word + total_gaps
    if total_word <= effective_ht or total_gaps <= 0:
        return 1.0
    avail_gaps = max(0.0, effective_ht - text_ht_word)
    return avail_gaps / total_gaps


def prepend_front_matter(docx_path: Path, paras: list[dict], style: Style) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.shared import Cm, Pt

    if not paras:
        return
    doc = Document(str(docx_path))
    if not doc.paragraphs:
        return

    align_map = {
        "center": WD_ALIGN_PARAGRAPH.CENTER,
        "left": WD_ALIGN_PARAGRAPH.LEFT,
        "right": WD_ALIGN_PARAGRAPH.RIGHT,
        "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
    }

    section = doc.sections[0]
    word_top_margin = section.top_margin.pt if section.top_margin else style.margin_top
    word_bottom_margin = section.bottom_margin.pt if section.bottom_margin else style.margin_bottom
    word_page_height = section.page_height.pt if section.page_height else 842.0
    word_content_ht = word_page_height - word_top_margin - word_bottom_margin
    word_page_width = section.page_width.pt if section.page_width else 595.0
    word_left_margin = section.left_margin.pt if section.left_margin else style.margin_left
    word_right_margin = section.right_margin.pt if section.right_margin else style.margin_right
    toc_tab_twips = int(
        (word_page_width - word_left_margin - word_right_margin - 30) * 20
    )

    footnotes: dict[int, tuple[str, float]] = {}
    text_paras = []
    for p in paras:
        if p.get("kind") == "footnote":
            footnotes[p["footnote_id"]] = (p["text"], p.get("size", 10.0))
        else:
            text_paras.append(p)

    page_scales: dict[int, float] = {}
    for pno, group in groupby(text_paras, key=lambda p: p["page"]):
        page_scales[pno] = _compute_gap_scale(
            list(group), word_top_margin, word_content_ht
        )

    first = doc.paragraphs[0]
    sep = first.insert_paragraph_before()
    sep.paragraph_format.space_before = Pt(0)
    sep.paragraph_format.space_after = Pt(0)
    sep.add_run().add_break(WD_BREAK.PAGE)

    cur_page = -1
    prev_y1 = 0.0

    for p in text_paras:
        pno = p["page"]
        scale = page_scales.get(pno, 1.0)

        np = sep.insert_paragraph_before()
        np.style = doc.styles["Normal"]
        pf = np.paragraph_format
        pf.alignment = align_map.get(p["align"], WD_ALIGN_PARAGRAPH.LEFT)
        pf.first_line_indent = Cm(style.indent_cm) if p.get("indent") else Cm(0)
        pf.space_after = Pt(0)

        if pno != cur_page:
            if pno > 0:
                pf.page_break_before = True
            cur_page = pno
            top_space = max(0.0, (p["y0"] - word_top_margin) * scale)
            pf.space_before = Pt(round(top_space, 1))
        else:
            gap = max(0.0, p["y0"] - prev_y1)
            pf.space_before = Pt(round(gap * scale, 1))

        prev_y1 = p["y1"]

        if p.get("is_toc_entry"):
            m = _TOC_ENTRY_RE.match(p["text"].strip())
            if m:
                _apply_toc_tab(np, toc_tab_twips)
                _style_run(np.add_run(m.group(1).strip() + "\t"), p["size"], style)
                _style_run(np.add_run(m.group(2)), p["size"], style)
                continue

        _style_run(
            np.add_run(p["text"]),
            min(max(p["size"], 6), 48),
            style,
            bold=p["bold"],
            italic=p["italic"],
        )

        for fn_id in p.get("footnote_refs", []):
            if fn_id in footnotes:
                _add_superscript_run(np, str(fn_id), style)

    for fn_id, (fn_text, fn_size) in sorted(footnotes.items()):
        sep_line = sep.insert_paragraph_before()
        sep_line.style = doc.styles["Normal"]
        sep_line.paragraph_format.space_before = Pt(6)
        sep_line.paragraph_format.space_after = Pt(0)
        _style_run(sep_line.add_run("_" * 20), fn_size, style)

        fn_para = sep.insert_paragraph_before()
        fn_para.style = doc.styles["Normal"]
        fn_para.paragraph_format.first_line_indent = Cm(0)
        fn_para.paragraph_format.space_before = Pt(2)
        fn_para.paragraph_format.space_after = Pt(0)
        _add_superscript_run(fn_para, str(fn_id), style, font_size=fn_size - 1)
        _style_run(fn_para.add_run(" " + fn_text), fn_size, style)

    doc.save(str(docx_path))


def trim_to_body(md: str) -> str:
    lines = md.split("\n")
    for i, line in enumerate(lines):
        if BODY_HEADING.match(line):
            return "\n".join(lines[i:])
    return md
