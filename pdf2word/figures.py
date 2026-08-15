"""extract vector figures from a pdf and drop plot-tables that ocr invented."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import fitz

_CAPTION = re.compile(
    r"(?:figure|fig\.|рисунок|рис\.|схема|диаграмма)\s*[\d.]+",
    re.IGNORECASE,
)
_AXIS_CELL = re.compile(r"^[-−–]?\d+[.,]?\d*$|^[A-ZА-Я]$|^ℤ$|^ℕ$|^ℝ$|^[NZRXY]$")
_SEPARATOR_CELL = re.compile(r"^:?-{2,}:?$")
_IMAGE_MD = re.compile(r"!\[[^\]]*\]\([^)]+\)")


@dataclass
class Figure:
    page: int
    name: str
    png: bytes
    caption: str
    width_pt: float
    height_pt: float


def parse_page_range(spec: str | None, page_count: int) -> list[int]:
    if not spec:
        return list(range(page_count))
    out: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return [p for p in out if 0 <= p < page_count]


def extract_figures(pdf_path: Path, page_range: str | None = None) -> list[Figure]:
    figures: list[Figure] = []
    with fitz.open(str(pdf_path)) as doc:
        pages = parse_page_range(page_range, len(doc))
        for page_no in pages:
            page = doc[page_no]
            for i, rect in enumerate(_figure_rects(page)):
                clip = _pad_rect(rect, page.rect, 3)
                pix = page.get_pixmap(matrix=fitz.Matrix(3, 3), clip=clip, alpha=False)
                name = f"figure-p{page_no}-{i}.png"
                figures.append(
                    Figure(
                        page=page_no,
                        name=name,
                        png=pix.tobytes("png"),
                        caption=_caption_near(page, clip),
                        width_pt=clip.width,
                        height_pt=clip.height,
                    )
                )
    return figures


def place_figures(md: str, figures: list[Figure]) -> tuple[str, dict[str, bytes]]:
    if not figures:
        return md, {}
    unused = list(figures)
    lines = md.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|"):
            j = i
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                j += 1
            block = lines[i:j]
            if _is_plot_table(block):
                caption = _caption_ahead(lines, j)
                fig = _take_figure(unused, caption)
                if fig is not None:
                    out.append(_image_md(fig))
                    i = j
                    continue
            out.extend(block)
            i = j
            continue
        out.append(lines[i])
        i += 1

    md = "\n".join(out)
    if unused:
        md = _insert_before_captions(md, unused)
    md = _apply_image_sizes(md, figures)
    images = {fig.name: fig.png for fig in figures}
    return md, images


def _figure_rects(page: fitz.Page) -> list[fitz.Rect]:
    clusters = _cluster_drawings(page)
    boxes: list[fitz.Rect] = []
    for cluster in clusters:
        if _is_frame(cluster, page.rect.width):
            continue
        box = _union_rects(d["rect"] for d in cluster)
        if box.width < 36 or box.height < 36:
            continue
        box = _expand_with_labels(page, box)
        if box.get_area() < 40 * 40:
            continue
        boxes.append(box)
    return _merge_neighbors(boxes)


def _cluster_drawings(page: fitz.Page) -> list[list[dict]]:
    drawings = []
    for d in page.get_drawings():
        rect = d.get("rect")
        if rect is None:
            continue
        if rect.height < 0.8 and rect.width > page.rect.width * 0.55:
            continue
        if rect.width < 0.8 and rect.height > page.rect.height * 0.55:
            continue
        drawings.append(d)
    if not drawings:
        return []

    pad = 10
    n = len(drawings)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    inflated = [_pad_rect(d["rect"], page.rect, pad) for d in drawings]
    for i in range(n):
        for j in range(i + 1, n):
            if inflated[i].intersects(inflated[j]):
                union(i, j)

    groups: dict[int, list[dict]] = {}
    for i, d in enumerate(drawings):
        groups.setdefault(find(i), []).append(d)
    return list(groups.values())


def _is_frame(cluster: list[dict], page_width: float) -> bool:
    if len(cluster) > 8:
        return False
    rects = [d["rect"] for d in cluster]
    if not all(r.width < 1.6 or r.height < 1.6 for r in rects):
        return False
    box = _union_rects(rects)
    return box.width > page_width * 0.42


def _expand_with_labels(page: fitz.Page, box: fitz.Rect) -> fitz.Rect:
    reach = _pad_rect(box, page.rect, 56)
    grown = fitz.Rect(box)
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        text = "".join(span["text"] for line in block["lines"] for span in line["spans"]).strip()
        if not text or len(text) > 48:
            continue
        if _CAPTION.search(text):
            continue
        bb = fitz.Rect(block["bbox"])
        if bb.width > page.rect.width * 0.55:
            continue
        if reach.intersects(bb):
            grown |= bb
    return grown


def _merge_neighbors(boxes: list[fitz.Rect]) -> list[fitz.Rect]:
    if len(boxes) < 2:
        return boxes
    changed = True
    while changed:
        changed = False
        merged: list[fitz.Rect] = []
        used = [False] * len(boxes)
        for i, a in enumerate(boxes):
            if used[i]:
                continue
            cur = fitz.Rect(a)
            for j, b in enumerate(boxes):
                if i == j or used[j]:
                    continue
                if _should_merge(cur, b):
                    cur |= b
                    used[j] = True
                    changed = True
            used[i] = True
            merged.append(cur)
        boxes = merged
    return boxes


def _should_merge(a: fitz.Rect, b: fitz.Rect) -> bool:
    gap = 88
    ay = fitz.Rect(a.x0 - gap, a.y0, a.x1 + gap, a.y1)
    if not ay.intersects(b):
        return False
    overlap_h = min(a.y1, b.y1) - max(a.y0, b.y0)
    return overlap_h > 0.35 * min(a.height, b.height)


def _caption_near(page: fitz.Page, box: fitz.Rect) -> str:
    below = fitz.Rect(box.x0 - 40, box.y1, box.x1 + 40, min(page.rect.y1, box.y1 + 48))
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        bb = fitz.Rect(block["bbox"])
        if not below.intersects(bb):
            continue
        text = "".join(span["text"] for line in block["lines"] for span in line["spans"])
        m = _CAPTION.search(text)
        if m:
            return _norm_caption(m.group(0))
    return ""


def _pad_rect(rect: fitz.Rect, page: fitz.Rect, pad: float) -> fitz.Rect:
    return fitz.Rect(
        max(page.x0, rect.x0 - pad),
        max(page.y0, rect.y0 - pad),
        min(page.x1, rect.x1 + pad),
        min(page.y1, rect.y1 + pad),
    )


def _union_rects(rects) -> fitz.Rect:
    acc = None
    for r in rects:
        acc = fitz.Rect(r) if acc is None else (acc | r)
    return acc or fitz.Rect()


def _is_plot_table(table_lines: list[str]) -> bool:
    rows = []
    for line in table_lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and all(_SEPARATOR_CELL.match(c) for c in cells if c):
            continue
        rows.append(cells)
    if len(rows) < 3:
        return False
    cells = [c for row in rows for c in row]
    filled = [c for c in cells if c]
    if not cells or not filled:
        return True
    if any(len(c) > 12 for c in filled):
        return False
    empty_ratio = 1 - len(filled) / len(cells)
    axis = sum(1 for c in filled if _AXIS_CELL.match(c))
    if empty_ratio >= 0.45 and all(len(c) <= 8 for c in filled):
        return True
    return axis >= 5 and axis / len(filled) >= 0.55


def _caption_ahead(lines: list[str], start: int) -> str:
    for line in lines[start : start + 8]:
        m = _CAPTION.search(line)
        if m:
            return _norm_caption(m.group(0))
    return ""


def _take_figure(unused: list[Figure], caption: str) -> Figure | None:
    if not unused:
        return None
    if caption:
        for i, fig in enumerate(unused):
            if fig.caption and fig.caption == caption:
                return unused.pop(i)
    return unused.pop(0)


def _insert_before_captions(md: str, unused: list[Figure]) -> str:
    lines = md.split("\n")
    out: list[str] = []
    for line in lines:
        m = _CAPTION.search(line)
        if m and unused:
            already = any(_IMAGE_MD.search(prev) for prev in out[-8:])
            cap = _norm_caption(m.group(0))
            match = next((i for i, fig in enumerate(unused) if fig.caption == cap), None)
            if not already and match is not None:
                fig = unused.pop(match)
                if out and out[-1].strip():
                    out.append("")
                    out.append(_image_md(fig))
                    out.append("")
        out.append(line)
    return "\n".join(out)


def _norm_caption(text: str) -> str:
    text = text.lower().replace("fig.", "figure").replace("рис.", "рисунок")
    text = re.sub(r"\s+", " ", text).strip().rstrip(".")
    return text


def is_caption_text(text: str) -> bool:
    return bool(_CAPTION.match(text.strip().lstrip("*").strip()))


def _image_md(fig: Figure) -> str:
    return (
        f"![]({fig.name})"
        f"{{width={fig.width_pt:.1f}pt height={fig.height_pt:.1f}pt}}"
    )


_EXISTING_IMAGE = re.compile(
    r"!\[([^\]]*)\]\((figure-[^)]+)\)(?:\{[^}]*\})?"
)


def _apply_image_sizes(md: str, figures: list[Figure]) -> str:
    by_name = {fig.name: fig for fig in figures}

    def repl(m: re.Match) -> str:
        fig = by_name.get(m.group(2))
        return _image_md(fig) if fig is not None else m.group(0)

    return _EXISTING_IMAGE.sub(repl, md)
