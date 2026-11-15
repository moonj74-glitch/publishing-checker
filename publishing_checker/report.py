"""Render a CheckResult as a plain-text report (deterministic, no timestamps)."""

from __future__ import annotations

import textwrap

from . import __version__
from .presentation import safe_text
from .check import DIFFERENCES, INCOMPLETE, PASS, PASS_LIMITED, CheckResult
from .findings import DIFFERENCE, ERROR, NOTE
from .readers import NOT_CHECKED

HEADLINES = {
    PASS: "PASS - the supported manuscript text matches the approved sources "
          "(after the documented normalization)",
    PASS_LIMITED: "PASS (LIMITED COVERAGE) - the supported text matches, but some content "
                  "in these files was not checked",
    DIFFERENCES: "DIFFERENCES FOUND - the manuscript does not match the approved sources",
    INCOMPLETE: "ERROR - CHECK INCOMPLETE - this is NOT a pass",
}

NOT_CERTIFIED = ("A matching text does not certify formatting or layout, factual accuracy, that the "
                 "manifest lists the right source versions, or readiness for publication.")

SCOPE = ("Scope: main-body text and the text of native footnotes/endnotes - chapter headings, "
         "chapter order, the text of every non-empty paragraph and each note's text and place, "
         "compared exactly after normalizing only spacing/line wrapping, "
         "invisible soft hyphens and zero-width spaces, and Unicode composition (README section 5). "
         "Not checked: formatting and layout, empty paragraphs and page breaks, table layout, "
         "images and any text inside them, headers/footers, note numbering, comments, whether the "
         "manifest lists the right files, or fitness for publication.")

WIDTH = 78


def _wrap(text: str, indent: str = "    ") -> list[str]:
    return textwrap.wrap(safe_text(text), WIDTH, initial_indent=indent, subsequent_indent=indent,
                         break_long_words=True, break_on_hyphens=False) or [indent]


def _num(n: int) -> str:
    return " FM." if n == 0 else f"{n:>3}."


def _overview(result: CheckResult, errors, diffs) -> list[str]:
    """One line per chapter: OK, or what is wrong with it."""
    lines = ["", "CHAPTER OVERVIEW", "-" * WIDTH]
    lines += _wrap("Text comparison by chapter, after the documented normalization. Content listed "
                   "as not checked is not included.", "  ")
    rows = [(n, label, protected) for n, label, _src, protected in result.sources]
    if not any(n == 0 for n, _, _ in rows) and any(0 in f.chapter_numbers for f in diffs + errors):
        rows.insert(0, (0, "Text before the first chapter heading", False))
    incomplete = result.status == INCOMPLETE
    for n, label, protected in rows:
        mine = [f for f in diffs if n in f.chapter_numbers]
        problems = []
        if any(f.kind == "Missing chapter" for f in mine):
            problems.append("MISSING (exact heading not found)")
        others = [f for f in mine if f.kind not in ("Missing chapter", "Wrong chapter order")]
        if others:
            text = f"{len(others)} difference{'s' if len(others) != 1 else ''}"
            style = sum(f.style_only for f in others)
            if style:
                text += " (quotes/dashes only)" if style == len(others) else f" ({style} quotes/dashes only)"
            problems.append(text)
        if any(f.kind == "Wrong chapter order" for f in mine):
            problems.append("out of order")
        errs = [f for f in errors if n in f.chapter_numbers]
        if errs:
            problems.append(f"{len(errs)} error{'s' if len(errs) != 1 else ''}")
        if problems:
            status = "!! " + ", ".join(problems)
        else:
            status = "no differences found (check incomplete)" if incomplete else "text matches"
        mark = " [PROTECTED]" if protected else ""
        row = _wrap(f"{_num(n)} {label}{mark}  -  {status}", "  ")
        lines += row[:1]
        if len(row) > 1:  # continuation lines sit under the chapter name
            lines += _wrap(" ".join(part.strip() for part in row[1:]), "       ")
    return lines


def render(result: CheckResult) -> str:
    status = result.status
    out: list[str] = []
    out.append(f"PUBLISHING CHECKER REPORT (version {__version__})")
    out.append("=" * WIDTH)
    out.append(f"RESULT: {HEADLINES[status]}")
    out.append("")
    out.append(f"Manifest:            {safe_text(result.manifest_path)}")
    out.append(f"Assembled manuscript: {safe_text(result.manuscript_path)}")
    if result.manifest and result.manifest.title:
        out.append(f"Title:               {safe_text(result.manifest.title)}")
    if result.sources:
        out.append("Approved sources (in manifest order):")
        for n, label, src, protected in result.sources:
            mark = "  [PROTECTED]" if protected else ""
            out.append(f"  {_num(n)} {safe_text(label)}  <-  {safe_text(src)}{mark}")

    errors = [f for f in result.findings if f.severity == ERROR]
    diffs = [f for f in result.findings if f.severity == DIFFERENCE]
    notes = [f for f in result.findings if f.severity == NOTE]
    protected_diffs = [f for f in diffs if f.protected]

    out.append("")
    out.append("SUMMARY")
    out.append("-" * WIDTH)
    out.append(f"  Errors (check could not be completed): {len(errors)}")
    out.append(f"  Differences:                            {len(diffs)}"
               + (f"  ({len(protected_diffs)} in PROTECTED chapters)" if protected_diffs else ""))
    out.append(f"  Notes (information only):               {len(notes)}")
    if result.compared:
        out.append(f"  Paragraphs compared: {result.expected_paragraphs} approved "
                   f"(including headings), {result.manuscript_paragraphs} in manuscript")
    style = [f for f in diffs if f.style_only]
    if style:
        which = (f"All {len(style)} differences have the same words and differ" if len(style) == len(diffs) > 1
                 else "The difference has the same words and differs" if len(diffs) == 1
                 else f"{len(style)} of the {len(diffs)} differences "
                      + ("has the same words and differs" if len(style) == 1 else "have the same words and differ"))
        out += _wrap(f"{which} only in quote marks, apostrophes, dashes or "
                     "ellipses (for example straight and curly quotes). Typesetting programs and Word's "
                     "AutoFormat often change these automatically. They still count as differences: make "
                     "the approved files and the manuscript use the same style, then check again.", "  ")
    if result.passed:
        out += _wrap("Every chapter heading, the chapter order and every non-empty paragraph of "
                     "supported text matched the approved sources after the documented normalization "
                     "(README section 5).", "  ")
        uncovered = [f for f in notes if f.kind == NOT_CHECKED]
        caveats = [f for f in notes if f.kind == "Document note"]
        for title, group in (("Not covered by this PASS (present in the files, not checked):", uncovered),
                             ("Compared, with caveats:", caveats)):
            if group:
                out += _wrap(title, "  ")
                for f in group:
                    out += _wrap(f.message, "    - ")[:1] + _wrap(f.message, "      ")[1:]
        out += _wrap(NOT_CERTIFIED, "  ")
    elif status == INCOMPLETE:
        out += _wrap("Fix the errors below and run the check again. Until then, do not rely on this "
                     "manuscript being correct.", "  ")
    out += _wrap(SCOPE, "  ")
    if result.inputs:
        out += ["", "INPUTS CHECKED", "-" * WIDTH]
        out += _wrap("Contents as read during this check. A file changed afterwards is not covered by "
                     "this report. Saving revalidates these exact hashes before publication and refuses "
                     "detected changes. This is a record of checked bytes, not a live certificate of "
                     "files that may continue to change.", "  ")
        for rec in result.inputs:
            out += _wrap(f"{rec.role}: {rec.display} ({rec.size:,} bytes)", "  ")
            out.append(f"    SHA-256 {safe_text(rec.sha256)}")
    if result.detailed:
        out += _overview(result, errors, diffs)

    counter = {ERROR: 0, DIFFERENCE: 0, NOTE: 0}
    prefix = {ERROR: "E", DIFFERENCE: "D", NOTE: "N"}
    for title, group in (("ERRORS", errors), ("DIFFERENCES", diffs), ("NOTES", notes)):
        if not group:
            continue
        out.append("")
        out.append(title)
        out.append("-" * WIDTH)
        for f in group:
            counter[f.severity] += 1
            tag = "PROTECTED CHAPTER - " if f.protected and f.severity != NOTE else ""
            out.append(f"[{prefix[f.severity]}{counter[f.severity]}] {tag}{safe_text(f.kind)}")
            if f.chapter:
                out += _wrap(f"Chapter: {f.chapter}")
            out += _wrap(f.message)
            if f.source:
                out += _wrap(f"Approved source: {f.source}")
            if f.manuscript:
                out += _wrap(f"Manuscript: {f.manuscript}")
            if f.expected:
                out += _wrap(f'Expected: "{f.expected}"')
            if f.actual:
                out += _wrap(f'Actual:   "{f.actual}"')
            for d in f.details:
                out += _wrap(d)
            out.append("")
    if out[-1] != "":
        out.append("")
    if any(f.kind == "Changed passage" for f in diffs):
        out.append("[[ ]] marks the part of a paragraph that differs.")
    out.append(f"RESULT: {status}")
    return "\n".join(out) + "\n"
