"""cli entry and conversion pipeline."""

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

from pdf2word.figures import extract_figures, place_figures
from pdf2word.running import apply_running, detect_running, strip_running
from pdf2word.front_matter import (
    detect_front_pages,
    extract_front_matter,
    prepend_front_matter,
    trim_to_body,
)
from pdf2word.markdown import clean_markdown
from pdf2word.ocr import run_ocr
from pdf2word.settings import DEFAULT_PRESET, PRESETS, get_preset
from pdf2word.word import apply_figure_layout, run_pandoc, save_images, write_styles

_PRESET_HINTS = {
    "office": "calibri 11, everyday docs",
    "academic": "times 14, papers / lecture notes",
    "book": "times 12, printed books",
}


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _ask(prompt: str, default: str | None = None) -> str:
    hint = f" [{default}]" if default else ""
    while True:
        raw = input(f"{prompt}{hint}: ").strip()
        if raw:
            return raw
        if default is not None:
            return default


def _ask_choice(title: str, options: list[str]) -> str:
    print(title)
    for i, key in enumerate(options, 1):
        hint = _PRESET_HINTS.get(key, "")
        extra = f"  {hint}" if hint else ""
        print(f"  {i}) {key}{extra}")
    while True:
        raw = input("number: ").strip().lower()
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return options[int(raw) - 1]
        if raw in options:
            return raw
        print("enter a number from the list")


def check_deps(need_ocr: bool) -> None:
    if shutil.which("pandoc") is None:
        sys.exit("error: pandoc not found. install: brew install pandoc")
    if need_ocr:
        try:
            import marker  # noqa: F401
        except ImportError:
            sys.exit("error: marker-pdf is missing. pip install marker-pdf")


def main() -> None:
    ap = argparse.ArgumentParser(
        prog="pdf2word",
        description="convert pdf to docx",
    )
    ap.add_argument("input", type=Path, nargs="?", help="input pdf (or .md with --from-md)")
    ap.add_argument("-o", "--output", type=Path, default=None, help="output .docx")
    ap.add_argument(
        "--pages",
        default=None,
        help="page range, e.g. '0-9' or '0,5,10-20' (0-based)",
    )
    ap.add_argument(
        "--keep-md",
        action="store_true",
        help="keep intermediate markdown next to the docx",
    )
    ap.add_argument(
        "--from-md",
        action="store_true",
        help="input is already markdown, skip ocr",
    )
    ap.add_argument(
        "--no-math-fixes",
        action="store_true",
        help="disable congruence-sign heuristics",
    )
    ap.add_argument(
        "--front-pages",
        default="auto",
        help="front pages to restore from pdf: number, 'auto', or '0'",
    )
    ap.add_argument(
        "--pdf",
        type=Path,
        default=None,
        help="source pdf for front pages when using --from-md",
    )
    ap.add_argument(
        "--preset",
        default=None,
        choices=sorted(PRESETS),
        help="page style: office, academic, book (asked in the terminal if omitted)",
    )
    args = ap.parse_args()

    if args.input is None:
        if not _interactive():
            sys.exit("file not found: pass an input path")
        args.input = Path(_ask("input file"))

    if not args.input.exists():
        sys.exit(f"file not found: {args.input}")

    if args.input.suffix.lower() == ".md":
        args.from_md = True

    if args.preset is None:
        if _interactive():
            args.preset = _ask_choice("preset:", sorted(PRESETS))
        else:
            args.preset = DEFAULT_PRESET
    style = get_preset(args.preset)

    if args.output is None and _interactive():
        default_out = str(args.input.with_suffix(".docx"))
        args.output = Path(_ask("output file", default_out))

    if args.from_md and args.pdf is None and _interactive():
        raw = input("source pdf for cover/toc (enter to skip): ").strip()
        args.pdf = Path(raw) if raw else None

    check_deps(need_ocr=not args.from_md)

    docx_path = args.output or args.input.with_suffix(".docx")

    pdf_source = args.pdf if args.from_md else args.input
    if pdf_source is not None and not Path(pdf_source).exists():
        pdf_source = None

    front_pages = 0
    if pdf_source is not None and args.front_pages != "0":
        if args.front_pages == "auto":
            front_pages = detect_front_pages(Path(pdf_source))
        else:
            front_pages = int(args.front_pages)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        styles = tmp_dir / "styles.docx"
        write_styles(styles, style)

        pages = args.pages
        if front_pages > 0 and not args.from_md and not args.pages:
            import fitz

            with fitz.open(str(args.input)) as doc:
                last = len(doc) - 1
            pages = f"{front_pages}-{last}"

        if args.from_md:
            print(f"reading markdown: {args.input.name}")
            markdown, images = args.input.read_text(encoding="utf-8"), {}
            src_dir = args.input.resolve().parent
        else:
            print(f"ocr: {args.input.name}")
            markdown, images = run_ocr(args.input, pages)
            src_dir = tmp_dir

        print("cleaning markdown")
        markdown = clean_markdown(markdown, math_fixes=not args.no_math_fixes)
        if front_pages > 0 and args.from_md:
            markdown = trim_to_body(markdown)

        figures = []
        running = None
        if pdf_source is not None:
            running = detect_running(Path(pdf_source), pages)
            if running:
                print("running header/footer from pdf")
                markdown = strip_running(markdown, running)
            figures = extract_figures(Path(pdf_source), pages)
            if figures:
                print(f"figures from pdf: {len(figures)}")
                markdown, fig_images = place_figures(markdown, figures)
                images.update(fig_images)

        md_path = tmp_dir / (args.input.stem + ".md")
        md_path.write_text(markdown, encoding="utf-8")
        save_images(images, tmp_dir)

        if args.keep_md:
            kept = docx_path.with_suffix(".md")
            kept.write_text(markdown, encoding="utf-8")
            print(f"markdown saved: {kept}")

        print("building docx")
        run_pandoc(md_path, docx_path, styles, [tmp_dir, src_dir])
        if figures:
            apply_figure_layout(docx_path, figures, style)
        if running:
            apply_running(docx_path, running, style)

    if front_pages > 0 and pdf_source is not None:
        print(f"restoring front pages from pdf ({front_pages})")
        paras = extract_front_matter(Path(pdf_source), front_pages)
        prepend_front_matter(docx_path, paras, style)

    print(f"done: {docx_path}")
