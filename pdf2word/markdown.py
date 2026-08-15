"""fix ocr artifacts in markdown before pandoc."""

import re

from pdf2word.settings import is_header_junk


def _fix_math_segment(tex: str) -> str:
    # old tex fonts -> commands pandoc understands
    tex = re.sub(r"\{\\bf\s+([^{}]*)\}", r"\\mathbf{\1}", tex)
    tex = re.sub(r"\{\\rm\s+([^{}]*)\}", r"\\mathrm{\1}", tex)
    tex = re.sub(r"\{\\it\s+([^{}]*)\}", r"\\mathit{\1}", tex)
    tex = re.sub(r"\{\\cal\s+([^{}]*)\}", r"\\mathcal{\1}", tex)
    tex = re.sub(
        r"\\(Lambda|equiv|wedge|vee|Leftrightarrow|to|dots|cdots|ldots)(?=[a-zA-Z])",
        r"\\\1 ",
        tex,
    )
    tex = re.sub(r"(?<![<>=!:])={2,}(?!=)", "=", tex)
    return tex


def _unnest_commands_in_text(tex: str) -> str:
    # pull \equiv etc. out of \text{...}
    pattern = re.compile(r"\\text\{([^{}]*?)\\(equiv|Leftrightarrow|to|Lambda)\s*([^{}]*)\}")
    prev = None
    while prev != tex:
        prev = tex
        tex = pattern.sub(r"\\text{\1} \\\2 \\text{\3}", tex)
    tex = re.sub(r"\\text\{\s*\}", "", tex)
    return tex


def _fix_congruences(md: str) -> str:
    # ocr often reads ≡ as в / b / \to
    out_lines = []
    for line in md.split("\n"):
        if "mod" in line:
            def fix_in_math(m: re.Match) -> str:
                body = m.group(1)
                body = re.sub(r"(?<=[\s}])B(?=[\s\\])", r"\\equiv", body)
                body = body.replace(r"\mathrm{B}", r"\equiv")
                body = re.sub(r"\\to\b", r"\\equiv", body)
                body = _unnest_commands_in_text(body)
                return f"${body}$"

            line = re.sub(r"\$([^$]+)\$", fix_in_math, line)
            line = re.sub(r"(?<=[\d)\$\s])\s[ВB]\s(?=[-–\d\$(])", " ≡ ", line)
            line = re.sub(r"(?<=[^\s.!?:;«])\s+В\s+", " ≡ ", line)
        line = re.sub(r"(?<=[A-Za-z0-9)\]$])\s+В\s+(?=[A-Za-z0-9($\[-])", " ≡ ", line)
        out_lines.append(line)
    return "\n".join(out_lines)


_SEPARATOR_CELL = re.compile(r"^:?-{2,}:?$")
_JUNK_CELL = re.compile(r"^[\s•·.*×]*$")


def _fix_tables(md: str) -> str:
    lines = md.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|"):
            j = i
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                j += 1
            out.extend(_rebuild_table(lines[i:j]))
            i = j
        else:
            out.append(lines[i])
            i += 1
    return "\n".join(out)


def _rebuild_table(table_lines: list[str]) -> list[str]:
    def parse_row(line: str) -> list[str]:
        return [c.strip() for c in line.strip().strip("|").split("|")]

    rows = [parse_row(line) for line in table_lines]
    rows = [r for r in rows if not all(_SEPARATOR_CELL.match(c) for c in r if c)]
    if not rows:
        return table_lines

    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]

    keep = [
        col for col in range(width)
        if any(not _JUNK_CELL.match(r[col]) for r in rows)
    ]
    if not keep:
        return table_lines
    rows = [[r[col] for col in keep] for r in rows]

    while len(rows) > 1 and all(_JUNK_CELL.match(c) for c in rows[0]):
        rows.pop(0)

    header, *body = rows
    compact = all(len(c) <= 8 for r in rows for c in r)
    sep = [":---:" if compact else "---"] * len(header)
    rebuilt = [header, sep, *body]
    return ["| " + " | ".join(r) + " |" for r in rebuilt]


_ENUM_BULLET = re.compile(
    r"^\s*[-*+]\s+("
    r"(?:\*\*)?\d+[.)]"
    r"|(?:\*\*)?\d+\.\d+"
    r"|(?:\*\*)?[a-zа-яё][.)]\s"
    r")",
    re.IGNORECASE,
)
_LIST_MARKER_START = re.compile(r"^(\d+|[a-zа-яё])([.)])(\s)", re.IGNORECASE)


def _unwrap_numbered_bullets(md: str) -> str:
    # marker wraps "1. text" as a bullet list
    out: list[str] = []
    for line in md.split("\n"):
        if _ENUM_BULLET.match(line):
            text = re.sub(r"^\s*[-*+]\s+", "", line)
            text = _LIST_MARKER_START.sub(r"\1\\\2\3", text)
            if out and out[-1].strip():
                out.append("")
            out.append(text)
        else:
            out.append(line)
    return "\n".join(out)


_TEX_LINE = re.compile(r"^\s*\\?[\w\s,.;:+\-*/=<>()\[\]^_{}|!'`~]*\\[a-zA-Z]{2,}")


def _wrap_bare_tex_lines(md: str) -> str:
    # display math sometimes comes without $$
    out = []
    for line in md.split("\n"):
        stripped = line.strip()
        if (
            stripped
            and "$" not in stripped
            and not stripped.startswith(("#", "|", "-", "*", ">", "!"))
            and re.search(r"\\[a-zA-Z]{2,}", stripped)
            and _TEX_LINE.match(stripped)
        ):
            tail = ""
            while stripped and stripped[-1] in ".,;":
                tail = stripped[-1] + tail
                stripped = stripped[:-1].rstrip()
            out.append(f"$${stripped}$$ {tail}".rstrip())
        else:
            out.append(line)
    return "\n".join(out)


def _merge_split_math_envs(md: str) -> str:
    # stitch a split \begin{array} ... \end{array}
    lines = md.split("\n")
    out: list[str] = []
    i = 0

    def n_begin(s: str) -> int:
        return len(re.findall(r"\\begin\{array\}", s))

    def n_end(s: str) -> int:
        return len(re.findall(r"\\end\{array\}", s))

    while i < len(lines):
        depth = n_begin(lines[i]) - n_end(lines[i])
        if depth > 0:
            collected = [lines[i].replace("$$", "").strip()]
            j = i + 1
            while j < len(lines) and depth > 0 and j - i < 60:
                depth += n_begin(lines[j]) - n_end(lines[j])
                collected.append(lines[j].replace("$$", "").strip())
                j += 1
            if depth <= 0:
                out.append("$$" + " ".join(c for c in collected if c) + "$$")
                i = j
                continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def _extract_tasks_from_block(content: str) -> list[tuple[int, str]]:
    pat = re.compile(r"(?:(?<=\})|(?:^))\s*(\d{3,4})\.\s*")
    positions = [(m.start(), m.end(), int(m.group(1))) for m in pat.finditer(content)]
    if not positions:
        return []
    tasks: list[tuple[int, str]] = []
    for i, (_, end, num) in enumerate(positions):
        next_start = positions[i + 1][0] if i + 1 < len(positions) else len(content)
        formula = content[end:next_start].strip()
        if formula:
            tasks.append((num, formula))
    return tasks


def _split_merged_cases_blocks(md: str) -> str:
    # two-column systems glued into one $$ \begin{cases} $$
    bc = "\\begin{cases}"
    ec = "\\end{cases}"
    lbc = len(bc)
    lec = len(ec)

    def extract_top_level_systems(content: str) -> list[str]:
        systems: list[str] = []
        depth = 0
        sys_start = -1
        pos = 0
        n = len(content)

        while pos < n:
            if content[pos : pos + lbc] == bc:
                if depth == 0:
                    sys_start = pos
                depth += 1
                pos += lbc
            elif content[pos : pos + lec] == ec:
                depth = max(0, depth - 1)
                pos += lec
                if depth == 0 and sys_start >= 0:
                    sys_body = content[sys_start:pos]
                    rest = content[pos:]
                    pm = re.match(r"\s*(p\s*=\s*\d+[.,]?)\s*", rest)
                    if pm:
                        sys_body = sys_body + " " + pm.group(1).strip()
                        pos += pm.end()
                    sys_body = re.sub(
                        r"(?<!\w)\d{3,4}\.\s*(?=\\begin\{cases\})",
                        "",
                        sys_body,
                    )
                    systems.append(sys_body.strip())
                    sys_start = -1
            else:
                pos += 1

        return systems

    def process_block(m: re.Match) -> str:
        content = m.group(1)
        if content.count(bc) <= 1:
            return m.group(0)

        systems = extract_top_level_systems(content)
        if len(systems) <= 1:
            return m.group(0)

        seen: list[str] = []
        for s in systems:
            key = re.sub(r"\s+", " ", s)
            if key not in seen:
                seen.append(key)

        if len(seen) == 1:
            return f"$${seen[0]}$$"
        return "\n\n".join(f"$${s}$$" for s in seen)

    return re.sub(
        r"\$\$(\\begin\{cases\}.+?)\$\$",
        process_block,
        md,
        flags=re.DOTALL,
    )


def _split_merged_task_lines(md: str) -> str:
    # two-column problem lists glued into one line / $$ block
    inline_task_re = re.compile(r"(\d{3,4})\.\s+(\$[^$\n]+\$)")
    floating_label_re = re.compile(r"^(\d{3,4})\.?\s*$")
    display_block_re = re.compile(r"\$\$(.+)\$\$", re.DOTALL)
    task_in_math_re = re.compile(r"(?:(?<=\})|^)\s*(\d{3,4})\.\s*")

    lines = md.split("\n")
    out: list[str] = []
    i = 0

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        dm = display_block_re.fullmatch(stripped)
        if dm:
            content = dm.group(1)
            task_pos = list(task_in_math_re.finditer(content))
            pmod_count = len(re.findall(r"\\pmod\{[^}]+\}", content))

            if re.search(r"\}\s*\d{3,4}\.", content) and len(task_pos) >= 2:
                tasks = _extract_tasks_from_block(content)
                if len(tasks) >= 2:
                    for num, formula in sorted(tasks, key=lambda t: t[0]):
                        out.append(f"**{num}.** ${formula.strip()}$  ")
                    i += 1
                    continue

            if len(task_pos) == 1 and pmod_count >= 2 and i + 1 < len(lines):
                next_stripped = lines[i + 1].strip()
                lbl = floating_label_re.fullmatch(next_stripped)
                if lbl:
                    second_num = int(lbl.group(1))
                    bnd = re.search(r"(\\pmod\{[^}]+\})([0-9])", content)
                    if bnd:
                        split_at = bnd.start() + len(bnd.group(1))
                        first_num = int(task_pos[0].group(1))
                        first_formula = content[task_pos[0].end():split_at].strip()
                        second_formula = content[split_at:].strip()
                        for num, formula in sorted(
                            [(first_num, first_formula), (second_num, second_formula)],
                            key=lambda t: t[0],
                        ):
                            out.append(f"**{num}.** ${formula}$  ")
                        i += 2
                        continue

        if (
            stripped.count("**") >= 4
            and re.search(r"\*\*\d{3,4}\.\*\*.*\*\*\d{3,4}\.\*\*", stripped)
        ):
            parts = re.split(r"(\*\*\d{3,4}\.\*\*)", stripped)
            items = []
            for j in range(1, len(parts), 2):
                header = parts[j]
                body = parts[j + 1].strip() if j + 1 < len(parts) else ""
                items.append(f"{header} {body}  ".strip())
            if len(items) >= 2:
                out.extend(items)
                i += 1
                continue

        inline_tasks = inline_task_re.findall(stripped)
        if len(inline_tasks) >= 2:
            for num, formula in sorted(inline_tasks, key=lambda t: int(t[0])):
                out.append(f"**{num}.** {formula}  ")
            i += 1
            continue

        out.append(line)
        i += 1

    return "\n".join(out)


def _resort_task_sequences(md: str) -> str:
    # sort consecutive **nnn.** lines by problem number
    task_line_re = re.compile(r"^\*\*(\d{3,4})\.\*\*\s+")
    lines = md.split("\n")
    out: list[str] = []
    buf: list[str] = []

    def flush_buf() -> None:
        if len(buf) >= 2:
            buf.sort(key=lambda l: int(task_line_re.match(l).group(1)))  # type: ignore[union-attr]
        out.extend(buf)
        buf.clear()

    for line in lines:
        if task_line_re.match(line):
            buf.append(line)
        else:
            flush_buf()
            out.append(line)

    flush_buf()
    return "\n".join(out)


def _drop_junk_headers(md: str) -> str:
    out = []
    for line in md.split("\n"):
        if line.strip() and is_header_junk(line):
            continue
        out.append(line)
    return "\n".join(out)


def _unwrap_math_fences(md: str) -> str:
    # marker sometimes wraps unparsed math in a fence; leave real code alone
    def repl(m: re.Match) -> str:
        body = m.group(1)
        if re.search(r"\$\$|\\begin\{cases\}|\\pmod\{", body):
            return body.strip("\n")
        return m.group(0)

    md = re.sub(r"^```[^\n]*\n(.*?)^```\s*$", repl, md, flags=re.MULTILINE | re.DOTALL)
    md = re.sub(r"^~~~[^\n]*\n(.*?)^~~~\s*$", repl, md, flags=re.MULTILINE | re.DOTALL)
    return md


def clean_markdown(md: str, math_fixes: bool = True) -> str:
    md = md.replace("\u00ad", "")
    md = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", md)
    md = _drop_junk_headers(md)
    md = _unwrap_math_fences(md)

    md = _split_merged_cases_blocks(md)
    md = _split_merged_task_lines(md)
    md = _resort_task_sequences(md)
    md = _merge_split_math_envs(md)
    md = _wrap_bare_tex_lines(md)
    md = _fix_tables(md)
    md = _unwrap_numbered_bullets(md)

    md = re.sub(r"\$\$([^$]+)\$\$", lambda m: f"$${_fix_math_segment(m.group(1))}$$", md)
    md = re.sub(
        r"(?<!\$)\$([^$\n]+)\$(?!\$)",
        lambda m: f"${_fix_math_segment(m.group(1))}$",
        md,
    )

    if math_fixes:
        md = _fix_congruences(md)

    md = re.sub(r"\$\$\s*\$\$", "", md)
    md = re.sub(r"(?<!\$)\$\s+\$(?!\$)", "", md)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md
