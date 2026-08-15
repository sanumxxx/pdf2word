"""build the docx via pandoc and apply default styles."""

import subprocess
import sys
from pathlib import Path

from pdf2word.settings import Style


def write_styles(path: Path, style: Style) -> None:
    # start from pandoc's default styles, then set font/margins
    try:
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Cm, Pt, RGBColor
    except ImportError:
        sys.exit("error: python-docx is missing. pip install python-docx")

    with open(path, "wb") as f:
        subprocess.run(
            ["pandoc", "--print-default-data-file", "reference.docx"],
            stdout=f,
            check=True,
        )

    doc = Document(str(path))
    section = doc.sections[0]
    section.top_margin = Pt(style.margin_top)
    section.bottom_margin = Pt(style.margin_bottom)
    section.left_margin = Pt(style.margin_left)
    section.right_margin = Pt(style.margin_right)

    styles = doc.styles

    def get_style(name: str):
        try:
            return styles[name]
        except KeyError:
            return None

    def set_font(st, size: int, bold: bool | None = None, italic: bool | None = None):
        st.font.name = style.font
        st.font.size = Pt(size)
        st.font.color.rgb = RGBColor(0, 0, 0)
        if bold is not None:
            st.font.bold = bold
        if italic is not None:
            st.font.italic = italic

    base = get_style("Normal")
    set_font(base, style.body_pt)
    base.paragraph_format.line_spacing = style.line_spacing
    base.paragraph_format.space_before = Pt(0)
    base.paragraph_format.space_after = Pt(0)

    for name in ("Body Text", "First Paragraph"):
        st = get_style(name)
        if st is None:
            continue
        set_font(st, style.body_pt)
        pf = st.paragraph_format
        pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        pf.first_line_indent = Cm(style.indent_cm)
        pf.line_spacing = style.line_spacing
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)

    st = get_style("Compact")
    if st is not None:
        set_font(st, style.body_pt)
        pf = st.paragraph_format
        pf.alignment = WD_ALIGN_PARAGRAPH.LEFT
        pf.first_line_indent = Cm(0)

    st = get_style("Caption")
    if st is not None:
        set_font(st, style.body_pt, italic=False)
        pf = st.paragraph_format
        pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pf.first_line_indent = Cm(0)
        pf.space_before = Pt(0)
        pf.space_after = Pt(12)

    st = get_style("Table")
    if st is not None:
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsmap, qn

        tbl_el = st.element
        tbl_pr = tbl_el.find(qn("w:tblPr"))
        if tbl_pr is None:
            tbl_pr = tbl_el.makeelement(qn("w:tblPr"), {})
            tbl_el.append(tbl_pr)
        old = tbl_pr.find(qn("w:tblBorders"))
        if old is not None:
            tbl_pr.remove(old)
        edge = '<w:{0} w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        borders = parse_xml(
            '<w:tblBorders xmlns:w="%s">%s</w:tblBorders>'
            % (
                nsmap["w"],
                "".join(
                    edge.format(e)
                    for e in ("top", "left", "bottom", "right", "insideH", "insideV")
                ),
            )
        )
        tbl_pr.append(borders)

    for level, size in style.heading_pt.items():
        st = get_style(f"Heading {level}")
        if st is None:
            continue
        set_font(st, size, bold=True, italic=(level == 4))
        pf = st.paragraph_format
        pf.alignment = WD_ALIGN_PARAGRAPH.CENTER if level == 1 else WD_ALIGN_PARAGRAPH.LEFT
        pf.space_before = Pt(12)
        pf.space_after = Pt(6)
        pf.first_line_indent = Cm(0)

    doc.save(str(path))


def run_pandoc(
    md_path: Path,
    docx_path: Path,
    styles: Path,
    resource_dirs: list[Path],
) -> None:
    resource_path = ":".join(str(d) for d in resource_dirs)
    subprocess.run(
        [
            "pandoc",
            str(md_path),
            "-f", "markdown+tex_math_dollars+link_attributes",
            "-t", "docx",
            "-o", str(docx_path),
            "--reference-doc", str(styles),
            "--resource-path", resource_path,
        ],
        check=True,
    )


def apply_figure_layout(docx_path: Path, figures: list, style: Style | None = None) -> None:
    """keep book size and center figures / captions like the source page."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    from pdf2word.figures import is_caption_text

    by_name = {fig.name: fig for fig in figures}
    doc = Document(str(docx_path))
    section = doc.sections[0]
    page_w = section.page_width.pt if section.page_width else 612
    left = section.left_margin.pt if section.left_margin else 72
    right = section.right_margin.pt if section.right_margin else 72
    column_pt = page_w - left - right

    def set_extent(drawing, width_pt: float, height_pt: float) -> None:
        if width_pt > column_pt:
            scale = column_pt / width_pt
            width_pt *= scale
            height_pt *= scale
        cx = int(round(width_pt * 12700))
        cy = int(round(height_pt * 12700))
        for extent in drawing.iter(qn("wp:extent")):
            extent.set("cx", str(cx))
            extent.set("cy", str(cy))
        for ext in drawing.iter(qn("a:ext")):
            ext.set("cx", str(cx))
            ext.set("cy", str(cy))

    paras = list(doc.paragraphs)
    for i, para in enumerate(paras):
        drawings = para._element.findall(".//" + qn("w:drawing"))
        if not drawings:
            continue
        fig = None
        for node in para._element.iter(qn("pic:cNvPr")):
            fig = by_name.get(node.get("descr") or "")
            if fig is not None:
                break
        if fig is None:
            continue
        for drawing in drawings:
            set_extent(drawing, fig.width_pt, fig.height_pt)
        para.style = "Normal"
        pf = para.paragraph_format
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pf.first_line_indent = Cm(0)
        pf.left_indent = Cm(0)
        pf.space_before = Pt(12)
        pf.space_after = Pt(6)
        nxt = paras[i + 1] if i + 1 < len(paras) else None
        if nxt is not None and is_caption_text(nxt.text):
            nxt.style = "Caption"
            nxt.alignment = WD_ALIGN_PARAGRAPH.CENTER
            npf = nxt.paragraph_format
            npf.first_line_indent = Cm(0)
            npf.left_indent = Cm(0)
            npf.space_before = Pt(0)
            npf.space_after = Pt(12)

    doc.save(str(docx_path))


def save_images(images: dict, md_dir: Path) -> None:
    for name, img in images.items():
        path = md_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(img, (bytes, bytearray)):
            path.write_bytes(img)
        else:
            img.save(path)
