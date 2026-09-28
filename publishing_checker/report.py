"""Render a CheckResult as a plain-text report (deterministic, no timestamps)."""

from __future__ import annotations

import textwrap

from . import __version__
from .check import DIFFERENCES, INCOMPLETE, PASS, CheckResult
from .findings import DIFFERENCE, ERROR, NOTE

HEADLINES = {
    PASS: "PASS - the manuscript matches the approved sources",
    DIFFERENCES: "DIFFERENCES FOUND - the manuscript does not match the approved sources",
    INCOMPLETE: "ERROR - CHECK INCOMPLETE - this is NOT a pass",
}

SCOPE = ("Scope: main-body text only - chapter headings, order and paragraph text, compared exactly "
         "after the documented whitespace/Unicode normalization. Not checked: formatting, layout, "
         "images, headers/footers, footnotes, comments, citations, or fitness for publication.")

WIDTH = 78


def _wrap(text: str, indent: str = "    ") -> list[str]:
    return textwrap.wrap(text, WIDTH, initial_indent=indent, subsequent_indent=indent,
                         break_long_words=True, break_on_hyphens=False) or [indent]


def render(result: CheckResult) -> str:
    status = result.status
    out: list[str] = []
    out.append(f"PUBLISHING CHECKER REPORT (version {__version__})")
    out.append("=" * WIDTH)
    out.append(f"RESULT: {HEADLINES[status]}")
    out.append("")
    out.append(f"Manifest:            {result.manifest_path}")
    out.append(f"Assembled manuscript: {result.manuscript_path}")
    if result.manifest and result.manifest.title:
        out.append(f"Title:               {result.manifest.title}")
    if result.sources:
        out.append("Approved sources (in manifest order):")
        for n, (label, src, protected) in enumerate(result.sources, start=1):
            mark = "  [PROTECTED]" if protected else ""
            out.append(f"  {n:>2}. {label}  <-  {src}{mark}")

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
    if status == PASS:
        out += _wrap("Every chapter heading, the chapter order and every paragraph matched the "
                     "approved sources exactly.", "  ")
    elif status == INCOMPLETE:
        out += _wrap("Fix the errors below and run the check again. Until then, do not rely on this "
                     "manuscript being correct.", "  ")
    out += _wrap(SCOPE, "  ")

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
            out.append(f"[{prefix[f.severity]}{counter[f.severity]}] {tag}{f.kind}")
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
