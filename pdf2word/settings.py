"""presets and shared filters."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Style:
    font: str
    body_pt: int
    indent_cm: float
    margin_top: float
    margin_bottom: float
    margin_left: float
    margin_right: float
    heading_pt: dict[int, int]
    line_spacing: float


# everyday documents
OFFICE = Style(
    font="Calibri",
    body_pt=11,
    indent_cm=0,
    margin_top=72,
    margin_bottom=72,
    margin_left=72,
    margin_right=72,
    heading_pt={1: 16, 2: 13, 3: 12, 4: 11},
    line_spacing=1.15,
)

# papers, theses, lecture notes (tnr 14, gost-like)
ACADEMIC = Style(
    font="Times New Roman",
    body_pt=14,
    indent_cm=1.25,
    margin_top=71,
    margin_bottom=55,
    margin_left=71,
    margin_right=71,
    heading_pt={1: 16, 2: 15, 3: 14, 4: 14},
    line_spacing=1.0,
)

# printed books / scans
BOOK = Style(
    font="Times New Roman",
    body_pt=12,
    indent_cm=1.0,
    margin_top=57,
    margin_bottom=57,
    margin_left=57,
    margin_right=57,
    heading_pt={1: 16, 2: 14, 3: 12, 4: 12},
    line_spacing=1.15,
)

PRESETS = {
    "office": OFFICE,
    "academic": ACADEMIC,
    "book": BOOK,
}

DEFAULT_PRESET = "office"


def get_preset(name: str) -> Style:
    key = name.lower().strip()
    if key not in PRESETS:
        known = ", ".join(PRESETS)
        raise ValueError(f"unknown preset {name!r}. use: {known}")
    return PRESETS[key]


HEADER_JUNK = (
    re.compile(r"репозиторий", re.IGNORECASE),
)

TOC_TITLES = frozenset({
    "содержание",
    "оглавление",
    "contents",
    "table of contents",
    "inhaltsverzeichnis",
    "sommaire",
    "índice",
    "indice",
    "spis treści",
})

CHAPTER_START = re.compile(r"^\s*1[\s.]+[A-ZА-ЯЁ]")
BODY_HEADING = re.compile(r"^#{1,6}\s+1[\s.]+[A-ZА-ЯЁ]")


def is_header_junk(text: str) -> bool:
    return any(pat.search(text) for pat in HEADER_JUNK)
