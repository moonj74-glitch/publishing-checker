"""What the window shows besides the report text: an outline to navigate it,
colour marks, and a one-line summary banner.

Everything here only *presents* results. The outline and marks are read from
the rendered report text (already escaped for display by report.py), so the
window can never show a result the report does not contain, and none of this
code affects PASS, DIFFERENCES or ERROR. No Tkinter here: the window turns
these plain values into widgets, and the tests check them without a display.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .check import DIFFERENCES, INCOMPLETE, PASS, PASS_LIMITED, CheckResult
from .findings import DIFFERENCE, ERROR, NOTE
from .readers import NOT_CHECKED
from . import typography

SECTIONS = ("SUMMARY", "INPUTS CHECKED", "CHAPTER OVERVIEW", "ERRORS", "DIFFERENCES", "NOTES")
FINDING_KINDS = {"E": "error", "D": "difference", "N": "note"}

_RULE = re.compile(r"^(-{20,}|={20,})$")
_FINDING = re.compile(r"^\[([EDN])(\d+)\] (.*)$")
# The report's wording for a quote/dash-only difference (typography.STYLE_ONLY).
_STYLE_ONLY = typography.STYLE_ONLY.split(" (", 1)[0]
# A finding's message ends where its locations and quoted excerpts begin.
_MESSAGE_END = re.compile(r" (?:Approved source|Manuscript|Expected|Actual|Approved copy): ")
_OVERVIEW_ROW = re.compile(r"^  ( FM| {0,2}\d+)\. ")   # report._num(); a wrapped line is indented further
_OVERVIEW_STATUS = re.compile(r"\s+-\s+(text matches|no differences found \(check incomplete\)|!! .*)$")
_CHAPTER_REF = re.compile(r"Chapter: (.*?) \(manifest entry (\d+)\)")
_EXCERPT_LABEL = re.compile(r"^    (Expected|Actual):")
# Other fields of a finding: each one ends an Expected/Actual excerpt.
_OTHER_LABEL = re.compile(r"^    (Chapter|Approved source|Manuscript|Approved copy|Expected order|"
                          r"Found order|Out of place|Changed|Added|Removed|Appears|Not found)\b")
_COUNT = re.compile(r"^  (Errors \(check could not be completed\)|Differences):\s+(\d+)")


@dataclass(frozen=True)
class Entry:
    """One row of the navigator. `line` is the 1-based report line it shows."""
    line: int
    kind: str          # "section", "chapter", "error", "difference" or "note"
    label: str
    detail: str = ""
    status: str = ""   # chapters: "ok", "attention" or "incomplete"


@dataclass
class Outline:
    sections: list[Entry]
    chapters: list[Entry]
    findings: list[Entry]


@dataclass(frozen=True)
class Span:
    """A coloured stretch of report text: (line, column) positions with 1-based
    lines and 0-based columns in Python characters; the end is exclusive."""
    tag: str
    start: tuple[int, int]
    end: tuple[int, int]


def _sections(lines: list[str]) -> list[tuple[int, str]]:
    """(index, title) of each section heading: a known title above a rule."""
    return [(i, line) for i, line in enumerate(lines[:-1])
            if line in SECTIONS and _RULE.match(lines[i + 1])]


def _block_end(lines: list[str], start: int) -> int:
    """Index of the blank line that ends the block starting at `start`."""
    end = start + 1
    while end < len(lines) and lines[end].strip():
        end += 1
    return end


def outline(text: str) -> Outline:
    """Sections, chapters (from the chapter overview) and findings.

    A chapter points at its first finding when it has one, otherwise at its
    line in the chapter overview.
    """
    lines = text.split("\n")
    first_finding_for: dict[int, int] = {}
    findings: list[Entry] = []
    for i, line in enumerate(lines):
        m = _FINDING.match(line)
        if not m:
            continue
        block = " ".join(part.strip() for part in lines[i + 1:_block_end(lines, i)])
        ref = _CHAPTER_REF.search(block)
        chapter = ""
        if ref:
            first_finding_for.setdefault(int(ref.group(2)), i + 1)
            chapter = ref.group(1).strip().strip('"')
        label = f"[{m.group(1)}{m.group(2)}] {m.group(3)}"
        # Only the finding's own message counts, not the quoted manuscript text after it.
        if "Approved paragraph differs in the manuscript. " + _STYLE_ONLY in _MESSAGE_END.split(block)[0]:
            label += " (quotes/dashes only)"
        findings.append(Entry(i + 1, FINDING_KINDS[m.group(1)], label, chapter))
    sections: list[Entry] = []
    chapters: list[Entry] = []
    found = _sections(lines)
    for n, (index, title) in enumerate(found):
        sections.append(Entry(index + 1, "section", title.capitalize()))
        if title == "CHAPTER OVERVIEW":
            end = found[n + 1][0] if n + 1 < len(found) else len(lines)
            chapters = _chapters(lines, index + 2, end, first_finding_for)
    return Outline(sections, chapters, findings)


def _chapters(lines: list[str], start: int, end: int, first_finding_for: dict[int, int]) -> list[Entry]:
    rows: list[tuple[int, str]] = []
    for i in range(start, end):
        line = lines[i]
        if not line.strip():
            continue
        if _OVERVIEW_ROW.match(line):
            rows.append((i, line.strip()))
        elif rows and line.startswith("  "):
            rows[-1] = (rows[-1][0], rows[-1][1] + " " + line.strip())   # a wrapped row
    out = []
    for i, row in rows:
        m = _OVERVIEW_STATUS.search(row)
        status_text = m.group(1) if m else ""
        label = row[:m.start()].strip() if m else row
        status = ("attention" if status_text.startswith("!!") else
                  "incomplete" if status_text.startswith("no differences") else
                  "ok" if status_text else "")
        number = label.split(".", 1)[0].strip()
        target = first_finding_for.get(int(number)) if number.isdigit() else None
        out.append(Entry(target or i + 1, "chapter", label, status_text.lstrip("! ").strip(), status))
    return out


def marks(text: str) -> list[Span]:
    """Colour marks for the report text (display only)."""
    lines = text.split("\n")
    spans: list[Span] = []

    def whole(i: int, tag: str) -> None:
        spans.append(Span(tag, (i + 1, 0), (i + 1, len(lines[i]))))

    if lines and lines[0].startswith("PUBLISHING CHECKER REPORT"):
        whole(0, "title")
        if len(lines) > 1 and _RULE.match(lines[1]):
            whole(1, "rule")
    sections = _sections(lines)
    for i, _title in sections:
        whole(i, "section")
        whole(i + 1, "rule")
    for i, line in enumerate(lines):
        if line.startswith("RESULT: "):
            body = line[8:]
            tag = ("pass-limited" if body.startswith("PASS (LIMITED") else
                   "pass" if body.startswith("PASS") else
                   "differences" if body.startswith("DIFFERENCES") else
                   "error" if body.startswith("ERROR") else "")
            if tag:
                whole(i, "result-" + tag)
        m = _FINDING.match(line)
        if m:
            whole(i, "finding-" + FINDING_KINDS[m.group(1)])
        m = _COUNT.match(line)
        if m and int(m.group(2)):
            whole(i, "count-error" if m.group(1).startswith("Errors") else "count-difference")
    for n, (index, title) in enumerate(sections):
        if title == "CHAPTER OVERVIEW":
            end = sections[n + 1][0] if n + 1 < len(sections) else len(lines)
            spans += _overview_marks(lines, index + 2, end)
    spans += _excerpt_marks(lines)
    return spans


def _overview_marks(lines: list[str], start: int, end: int) -> list[Span]:
    spans = []
    i = start
    while i < end:
        if not _OVERVIEW_ROW.match(lines[i]):
            i += 1
            continue
        last = i
        while (last + 1 < end and lines[last + 1].startswith("  ") and lines[last + 1].strip()
               and not _OVERVIEW_ROW.match(lines[last + 1])):
            last += 1
        m = _OVERVIEW_STATUS.search(" ".join(lines[j].strip() for j in range(i, last + 1)))
        if m:
            tag = ("overview-attention" if m.group(1).startswith("!!") else
                   "overview-incomplete" if m.group(1).startswith("no differences") else "overview-ok")
            spans.append(Span(tag, (i + 1, 0), (last + 1, len(lines[last]))))
        i = last + 1
    return spans


def _closed(excerpt: str) -> bool:
    """True once a quoted excerpt has its closing quote. Until then a line that begins with a word
    like "Chapter" or "Added" is the author's own text, wrapped."""
    excerpt = excerpt.strip()
    return not excerpt.startswith('"') or (len(excerpt) > 1 and excerpt.endswith('"'))


def _excerpt_marks(lines: list[str]) -> list[Span]:
    """Expected/Actual labels, and the [[ ]] segments inside each excerpt
    (a marked segment may continue on the next, wrapped line)."""
    spans: list[Span] = []
    block = None             # "expected" or "actual" while inside an excerpt
    said = ""                # the excerpt so far
    open_at = None           # where an unmatched "[[" started
    for i, line in enumerate(lines):
        m = _EXCERPT_LABEL.match(line) if block is None or _closed(said) else None
        if m:
            block, open_at, said = m.group(1).lower(), None, line[m.end():]
            spans.append(Span("label-" + block, (i + 1, 4), (i + 1, 5 + len(m.group(1)))))
        elif (not line.strip() or not line.startswith("    ") or _FINDING.match(line)
              or (_OTHER_LABEL.match(line) and (block is None or _closed(said)))):
            block, open_at = None, None
            continue
        if block is None:
            continue
        if not m:
            said += " " + line.strip()
        col = 0
        while True:
            if open_at is None:
                found = line.find("[[", col)
                if found < 0:
                    break
                open_at, col = (i + 1, found), found + 2
            else:
                found = line.find("]]", col)
                if found < 0:
                    break
                spans.append(Span("changed-" + block, open_at, (i + 1, found + 2)))
                open_at, col = None, found + 2
    return spans


def tk_index(lines: list[str], position: tuple[int, int], wide_astral: bool) -> str:
    """A Tk text index for (line, column). Tk 8.6 counts a character above
    U+FFFF (an emoji, for example) as two positions; Tk 9 counts it as one."""
    line, col = position
    if wide_astral and 0 < line <= len(lines):
        col += sum(1 for ch in lines[line - 1][:col] if ord(ch) > 0xFFFF)
    return f"{line}.{col}"


# ---------------------------------------------------------------- banner --

BANNER_TITLES = {
    PASS: "✓  PASS — the manuscript text matches the approved chapters",
    PASS_LIMITED: "✓  PASS (LIMITED COVERAGE) — the text matches, but some content was not checked",
    DIFFERENCES: "✗  DIFFERENCES FOUND — the manuscript does not match the approved chapters",
    INCOMPLETE: "⚠  CHECK INCOMPLETE — this is not a pass",
}


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def banner(result: CheckResult, seconds: float | None = None) -> tuple[str, str]:
    """(title, details) for the coloured result banner."""
    errors = sum(1 for f in result.findings if f.severity == ERROR)
    diffs = [f for f in result.findings if f.severity == DIFFERENCE]
    notes = sum(1 for f in result.findings if f.severity == NOTE)
    unchecked = sum(1 for f in result.findings if f.kind == NOT_CHECKED)
    parts = []
    chapters = sum(1 for n, *_ in result.sources if n > 0)
    if chapters:
        parts.append(_plural(chapters, "chapter"))
    if result.compared:
        parts.append(f"{_plural(result.expected_paragraphs, 'paragraph')} compared")
    protected = sum(1 for f in diffs if f.protected)
    style = sum(1 for f in diffs if f.style_only)
    detail = [f"{protected} in {'a protected chapter' if protected == 1 else 'protected chapters'}"] if protected else []
    if style:
        detail.append("all quotes/dashes only" if style == len(diffs) else f"{style} quotes/dashes only")
    parts.append(_plural(len(diffs), "difference") + (f" ({'; '.join(detail)})" if detail else ""))
    parts.append(_plural(errors, "error"))
    if unchecked:
        parts.append(f"{unchecked} not checked (see Notes)")
    elif notes:
        parts.append(_plural(notes, "note"))
    if seconds is not None:
        parts.append(f"checked in {seconds:.1f} s")
    return BANNER_TITLES[result.status], " · ".join(parts)


# -------------------------------------------------------------- book map --

def book_map_layout(count: int, width: int, start: int = 0, gap: int = 2) -> list[tuple[int, int]]:
    """Left and right x of each chapter block in a strip `width` pixels wide,
    beginning at x = `start`. Blocks share the width evenly; the gap is
    dropped when blocks would be thinner than 6 pixels. Every block is at
    least 1 pixel wide, so very long books still show each chapter."""
    if count <= 0:
        return []
    usable = max(count, width - start)
    gap = gap if usable / count >= 6 else 0
    step = usable / count
    return [(start + round(i * step), start + max(round(i * step) + 1, round((i + 1) * step) - gap))
            for i in range(count)]


def block_at(layout: list[tuple[int, int]], x: float, end: float | None = None) -> int | None:
    """Index of the block under x. A gap belongs to the block on its left, and
    the last block reaches `end` (the strip's right edge, default its own)."""
    if not layout or x < layout[0][0]:
        return None
    for i in range(len(layout) - 1):
        if x < layout[i + 1][0]:
            return i
    return len(layout) - 1 if x <= (layout[-1][1] if end is None else max(end, layout[-1][1])) else None


# ------------------------------------------------------- comparison card --

def excerpts(text: str, line: int) -> tuple[str, str]:
    """(expected, actual) excerpts of the finding whose header is on `line`
    (1-based), with wrapped lines joined and the surrounding quotes removed;
    "" when the finding has none. Reads only what the report shows."""
    lines = text.split("\n")
    if not 0 < line <= len(lines) or not _FINDING.match(lines[line - 1]):
        return "", ""
    found = {"expected": "", "actual": ""}
    current = None
    for row in lines[line:_block_end(lines, line - 1)]:
        m = _EXCERPT_LABEL.match(row) if current is None or _closed(found[current]) else None
        if m:
            current = m.group(1).lower()
            found[current] = row[m.end():].strip()
        elif current and row.startswith("    ") and not (_OTHER_LABEL.match(row) and _closed(found[current])):
            found[current] += " " + row.strip()
        else:
            current = None
    for key, value in found.items():
        if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
            found[key] = value[1:-1]
    return found["expected"], found["actual"]


def segments(excerpt: str) -> list[tuple[str, bool]]:
    """Split an excerpt into (text, changed) pieces at the [[ ]] marks."""
    pieces: list[tuple[str, bool]] = []
    rest = excerpt
    while rest:
        start = rest.find("[[")
        end = rest.find("]]", start + 2) if start >= 0 else -1
        # A changed fragment may itself end in "]" (e.g. a note marker "[footnote]"):
        # the closing mark is the last two of a run of "]".
        while end >= 0 and rest.startswith("]", end + 2):
            end += 1
        if start < 0 or end < 0:
            pieces.append((rest, False))
            break
        if start:
            pieces.append((rest[:start], False))
        pieces.append((rest[start + 2:end], True))
        rest = rest[end + 2:]
    return pieces
