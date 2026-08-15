<div align="center">

# pdf2word

**PDF → editable Word.** Native equations, real figures, book headers.

[![Python](https://img.shields.io/badge/python-3.12+-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green?style=flat-square)](LICENSE)
[![GitHub stars](https://img.shields.io/github/stars/sanumxxx/pdf2word?style=flat-square)](https://github.com/sanumxxx/pdf2word/stargazers)
[![Last commit](https://img.shields.io/github/last-commit/sanumxxx/pdf2word?style=flat-square)](https://github.com/sanumxxx/pdf2word)
[![Pandoc](https://img.shields.io/badge/pandoc-required-blueviolet?style=flat-square)](https://pandoc.org/)
[![OCR](https://img.shields.io/badge/OCR-Marker%20%2F%20Surya-orange?style=flat-square)](https://github.com/VikParuchuri/marker)

Turn a scanned or born-digital PDF into a `.docx` you can actually edit:
formulas become Word equations, graphs stay graphs, running heads go to the header.

</div>

---

<p align="center">
  <img src="docs/compare-word.png" alt="Word output" width="48%">
  <img src="docs/compare-pdf.png" alt="Original PDF" width="48%">
</p>
<p align="center">
  <sub><b>Left:</b> Word output &nbsp;·&nbsp; <b>Right:</b> original PDF<br>
  Sample: Richard Hammack, <i>Book of Proof</i>, ch. 12 (CC BY-ND)</sub>
</p>

Same page, two files. The graph is still a graph, the caption sits under it, `224` / *Functions* is a header — not a stray first line.

## Why not Acrobat?

Acrobat’s “Export to Word” is a printout in a `.docx` wrapper. This tool rebuilds the document.

| | Acrobat / “save as Word” | **pdf2word** |
| :--- | :--- | :--- |
| Formulas | Pictures you cannot edit | Native **OMML** equations |
| Graphs & drawings | Often become broken tables | Cropped from the PDF at **book size** |
| Running headers | Dumped into the body (`224 Functions`) | Real Word **header / footer** + `PAGE` field |
| Captions | Random body text | Centered caption style |
| Cover, TOC, footnotes | Flattened or lost | Restored from the PDF text layer |
| Scanned / bad text layer | Garbage | OCR (Marker / Surya) |

## Killer features

- **Editable math** — LaTeX from OCR goes through Pandoc to Word equations, not screenshots of formulas.
- **Figures survive OCR** — a coordinate grid is not a table. Vector drawings are cut from the page, scaled to the original size, and centered.
- **Book chrome** — page number + chapter title become a real running header (odd/even mirrored). Footers too.
- **Academic presets** — `office` (Calibri 11), `academic` (Times 14, GOST-like margins), `book` (Times 12).
- **Front matter** — cover, table of contents, and footnotes pulled from the PDF instead of guessed by OCR.
- **OCR cleanup** — glued two-column tasks, `\begin{cases}`, congruence signs (`≡` vs «В»), fake bullet lists.
- **Fast rebuilds** — `--keep-md` once, then `--from-md` skips OCR and rebuilds the `.docx` in seconds.

## How it works

```text
 PDF ─┬─ Marker (Surya OCR) ─► Markdown + LaTeX
      │                              │
      ├─ figures (PyMuPDF) ──────────┤
      └─ headers / cover / TOC ──────┤
                                     ▼
                           cleanup ─► Pandoc ─► .docx (OMML)
```

1. **Marker** reads the page (layout, text, math, tables).
2. **Cleanup** fixes OCR artifacts before they reach Word.
3. **PyMuPDF** pulls vector figures and running headers from the original PDF — things OCR routinely mislabels.
4. **Pandoc** writes a `.docx` with native equations.
5. A last pass sets figure size/alignment and installs header/footer.

## Install

Needs **Python 3.12+** and [Pandoc](https://pandoc.org/).

```bash
brew install pandoc          # or: https://pandoc.org/installing.html
python3.12 -m venv .venv
./.venv/bin/pip install -r requirements.txt
```

The first run downloads OCR models (~3 GB) and can be slow on CPU. Later runs reuse the cache.

## Usage

```bash
./.venv/bin/python -m pdf2word
./.venv/bin/python -m pdf2word input.pdf -o output.docx
./.venv/bin/python -m pdf2word input.pdf --preset academic -o output.docx
./.venv/bin/python -m pdf2word input.pdf --pages "0-9" --keep-md
./.venv/bin/python -m pdf2word input.md --from-md --pdf input.pdf -o output.docx
```

No arguments + a terminal → interactive prompts (file, preset, output).

### Presets

| Preset | Use | Look |
| :--- | :--- | :--- |
| `office` | everyday docs | Calibri 11, 1″ margins |
| `academic` | papers / lecture notes | Times 14, GOST-like 20/15/20/20 mm, indent 1.25 cm |
| `book` | printed books | Times 12, ~2 cm margins |

### Options

| Flag | What it does |
| :--- | :--- |
| `-o`, `--output` | Output `.docx` |
| `--preset` | `office` / `academic` / `book` |
| `--pages` | Page range, **0-based**, e.g. `0-9` or `0,5,10-20` |
| `--keep-md` | Save intermediate Markdown next to the docx |
| `--from-md` | Skip OCR, rebuild from Markdown (`.md` input does this automatically) |
| `--pdf` | Source PDF for figures, headers, cover/TOC when using `--from-md` |
| `--front-pages` | `auto` (default), a number, or `0` to skip |
| `--no-math-fixes` | Disable congruence-sign heuristics |

Fonts, margins, and junk-header filters live in [`pdf2word/settings.py`](pdf2word/settings.py).

## Sample

Open-access math excerpt in [`samples/`](samples/): Richard Hammack, *[Book of Proof](https://richardhammack.github.io/BookOfProof/)* (CC BY-ND), chapter 12.

```bash
./.venv/bin/python -m pdf2word samples/book-of-proof-ch12.pdf \
  --pages 1 --preset academic --front-pages 0 \
  -o samples/book-of-proof-p2.docx
```

That is the page in the screenshots above.

## Limitations

- First OCR pass is heavy. Use `--keep-md` / `--from-md` while tweaking layout.
- On Apple Silicon the table model may fall back to CPU.
- Magazines and wild multi-column layouts still need a human pass.
- `--pages` is 0-based (`--pages 1` is the second page).

## License

[MIT](LICENSE). Sample PDFs keep their original licenses (see [`samples/README.md`](samples/README.md)).
