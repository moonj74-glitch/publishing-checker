"""Run a complete check: manifest -> sources -> manuscript -> findings."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from . import notes as note_text
from .compare import Comparer, Unit, consistency_guard, excerpt, whole_text_check
from .findings import DIFFERENCE, ERROR, NOTE, Finding
from .manifest import Manifest, load_manifest
from .readers import NOT_CHECKED, fingerprint, read_document
from .limits import InputBudget, ResourceLimit

PASS = "PASS"
PASS_LIMITED = "PASS (LIMITED COVERAGE)"   # text matches; some content in the files was not checked
DIFFERENCES = "DIFFERENCES"
INCOMPLETE = "ERROR"
# Both PASS forms exit 0 (compatible with version 1.2); the report's last line tells them apart.
EXIT_CODES = {PASS: 0, PASS_LIMITED: 0, DIFFERENCES: 1, INCOMPLETE: 2}


@dataclass
class InputRecord:
    """One input file exactly as it was read for this check."""
    role: str      # "Manifest", "Front matter", "Chapter 3 source", "Manuscript"
    path: str      # absolute path
    display: str   # name shown in the report
    size: int
    sha256: str    # fingerprint of the bytes that were parsed


@dataclass
class CheckResult:
    manifest_path: str
    manuscript_path: str
    manifest: Manifest | None
    findings: list[Finding]
    # (manifest position: 0 = front matter, label, file, protected)
    sources: list[tuple[int, str, str, bool]] = field(default_factory=list)
    expected_paragraphs: int = 0
    manuscript_paragraphs: int = 0
    compared: bool = False
    detailed: bool = False   # True when the chapter-by-chapter analysis ran
    inputs: list[InputRecord] = field(default_factory=list)

    @property
    def status(self) -> str:
        if any(f.severity == ERROR for f in self.findings):
            return INCOMPLETE
        if any(f.severity == DIFFERENCE for f in self.findings):
            return DIFFERENCES
        if not self.compared:  # never PASS unless a comparison really ran
            return INCOMPLETE
        if any(f.kind == NOT_CHECKED for f in self.findings):
            return PASS_LIMITED
        return PASS

    @property
    def passed(self) -> bool:
        return self.status in (PASS, PASS_LIMITED)

    @property
    def exit_code(self) -> int:
        return EXIT_CODES[self.status]

    @property
    def inputs_known(self) -> bool:
        return self.manifest is not None

    def protected_paths(self) -> list[str]:
        """Every input file; a saved report must never replace one of these."""
        paths = [self.manifest_path, self.manuscript_path]
        if self.manifest:
            paths += self.manifest.input_paths()
        return paths


def _same_file(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def changed_inputs(result: CheckResult) -> list[InputRecord]:
    """Inputs whose current contents differ from what this check read
    (including files that are now missing or unreadable)."""
    return [rec for rec in result.inputs if fingerprint(rec.path) != rec.sha256]


def run_check(manifest_path: str, manuscript_path: str) -> CheckResult:
    """Run the check. Every input is read once and fingerprinted (SHA-256);
    if any input's contents differ by the end of the check, the result is an
    ERROR, because the files may have been read in an inconsistent state."""
    try:
        result = _run_check(os.path.abspath(manifest_path), os.path.abspath(manuscript_path))
    except ResourceLimit as exc:
        return CheckResult(manifest_path, manuscript_path, None,
                           [Finding(ERROR, "Input safety limit", str(exc))])
    changed = changed_inputs(result)
    if changed:
        result.findings.append(Finding(ERROR, "Input changed during the check",
            "These files changed while they were being checked, so the result cannot be relied on: "
            + ", ".join(rec.display for rec in changed) + ". Run the check again when the files are "
            "no longer being edited or synchronised."))
    return result


def _record(result: CheckResult, role: str, path: str, display: str, size: int, sha256: str) -> None:
    if sha256:
        result.inputs.append(InputRecord(role, path, display, size, sha256))


def _run_check(manifest_path: str, manuscript_path: str) -> CheckResult:
    manifest, findings = load_manifest(manifest_path)
    result = CheckResult(manifest_path, manuscript_path, manifest, list(findings))
    if manifest is None:
        return result
    _record(result, "Manifest", manifest_path, os.path.basename(manifest_path), manifest.size, manifest.sha256)

    budget = InputBudget(bytes=manifest.size)

    def read_input(path, display, mode, leave_out=(), headers_footers=False):
        r = read_document(path, display, mode, leave_out, headers_footers)
        budget.add(r.size, r.paragraphs)
        return r

    headings = {c.heading for c in manifest.chapters}
    units: list[Unit] = []
    fatal = False

    front_body = []
    if manifest.front_matter_path:
        r = read_input(manifest.front_matter_path, manifest.front_matter_source, manifest.txt_paragraph_breaks)
        _record(result, "Front matter", manifest.front_matter_path, manifest.front_matter_source, r.size, r.sha256)
        for f in r.findings:
            f.chapter_numbers = [0]
        result.findings += r.findings
        result.sources.append((0, "Front matter", manifest.front_matter_source, False))
        if r.paragraphs is None:
            fatal = True
        else:
            front_body = r.paragraphs
    units.append(Unit(0, "Front matter (before the first chapter heading)", None,
                      manifest.front_matter_source or "(no front matter listed)", False, front_body))

    for ch in manifest.chapters:
        label = f'"{ch.heading}" (manifest entry {ch.number})'
        result.sources.append((ch.number, ch.heading, ch.source, ch.protected))
        r = read_input(ch.path, ch.source, manifest.txt_paragraph_breaks)
        _record(result, f"Chapter {ch.number} source", ch.path, ch.source, r.size, r.sha256)
        for f in r.findings:
            f.chapter_numbers = [ch.number]
        result.findings += r.findings
        if r.paragraphs is None:
            fatal = True
            continue
        body = r.paragraphs
        # A heading may carry a footnote/endnote; it is still recognised by its words,
        # and its exact text (with the note's place) is what the manuscript must match.
        starts_with_heading = note_text.plain(body[0].text) == ch.heading
        heading_text = body[0].text if starts_with_heading and manifest.sources_include_heading else ch.heading
        if manifest.sources_include_heading and not starts_with_heading:
            result.findings.append(Finding(ERROR, "Source heading mismatch",
                f'{ch.source}: the manifest says sources include their heading, but this file does not '
                f'start with the exact heading "{ch.heading}".', chapter=label, protected=ch.protected,
                source=f"{ch.source}, {body[0].location}", expected=ch.heading, actual=excerpt(body[0].text),
                chapter_numbers=[ch.number]))
        elif not manifest.sources_include_heading and starts_with_heading:
            result.findings.append(Finding(ERROR, "Source heading mismatch",
                f'{ch.source}: starts with its chapter heading, but the manifest says '
                '"sources_include_heading": false. Fix the manifest setting or the file.',
                chapter=label, protected=ch.protected, source=f"{ch.source}, {body[0].location}",
                chapter_numbers=[ch.number]))
        if starts_with_heading:
            body = body[1:]
        if not body:
            result.findings.append(Finding(ERROR, "Empty chapter source",
                f"{ch.source}: contains no chapter text (only the heading).", chapter=label,
                protected=ch.protected, source=ch.source, chapter_numbers=[ch.number]))
            fatal = True
            continue
        units.append(Unit(ch.number, label, heading_text, ch.source, ch.protected, body))
        headings.add(heading_text)

    if any(_same_file(manuscript_path, p) for p in manifest.input_paths()):
        result.findings.append(Finding(ERROR, "Invalid input",
            "The assembled manuscript is the manifest or one of the approved source files. "
            "Choose the assembled manuscript file."))
        fatal = True

    name = os.path.basename(manuscript_path)
    approved_hf = manifest.approved_headers_footers
    m = read_input(manuscript_path, name, manifest.txt_paragraph_breaks, manifest.epub_leave_out,
                   approved_hf is not None)
    hf_differences = _header_footer_findings(m, approved_hf, name) if approved_hf is not None else []
    _record(result, "Manuscript", manuscript_path, name, m.size, m.sha256)
    if manifest.epub_leave_out and not manuscript_path.lower().endswith(".epub"):
        m.findings.append(Finding(NOTE, "Document note", 'The manifest lists e-book pages to leave out '
            '("epub_leave_out"). The manuscript is not an EPUB, so nothing was left out.', source=name))
    approved = {p.text for u in units[1:] for p in u.body}
    if m.left_out:  # Paragraph breaks can change when a chapter is pasted onto another page.
        approved.update(" ".join(p.text for p in u.body) for u in units[1:] if u.body)
    for page, paras in m.left_out:   # a left-out page must not hold approved chapter text
        hit = next((p.text for p in paras if p.text in approved), None)
        if hit is None:
            joined = " ".join(p.text for p in paras)
            if joined in approved:
                hit = joined
        if hit is not None:
            m.findings.append(Finding(ERROR, "Manifest problem", f'"epub_leave_out": the left-out page '
                f"{page} contains approved chapter text. A page with chapter text cannot be left out.",
                source=name, actual=excerpt(hit)))
    for f in m.findings:  # readers label the file as a source; this one is the manuscript
        f.manuscript, f.source = f.source, ""
    result.findings += m.findings
    if m.paragraphs is None:
        fatal = True
    if fatal:
        result.findings.append(Finding(ERROR, "Check not completed",
            "The comparison was not run because an input above could not be used."))
        return result

    actual = m.paragraphs
    result.manuscript_paragraphs = len(actual)
    result.expected_paragraphs = sum(len(u.body) for u in units) + len(units) - 1

    # A chapter heading that also appears as an ordinary approved paragraph makes
    # chapter boundaries ambiguous: the text alone cannot say where a chapter starts.
    # One exception: approved front matter may contain the headings (a contents
    # page) when the manuscript begins with exactly that front matter, because
    # then those paragraphs are unambiguously the front matter.
    ambiguous = False
    search_from = 0
    front = units[0]
    if any(p.text in headings for p in front.body):
        prefix_matches = [p.text for p in actual[:len(front.body)]] == [p.text for p in front.body]
        if prefix_matches:
            search_from = len(front.body)
        else:
            ambiguous = True
            result.findings.append(Finding(ERROR, "Ambiguous chapter boundary",
                "The approved front matter contains chapter headings (for example a contents page). "
                "This is supported only when the manuscript begins with exactly the approved front "
                "matter, and it does not, so chapter boundaries cannot be located reliably. The first "
                "difference is shown below.", chapter=front.label, source=front.source_name,
                chapter_numbers=[0]))
    for u in units[1:]:
        for p in u.body:
            if p.text in headings:
                ambiguous = True
                result.findings.append(Finding(ERROR, "Ambiguous chapter boundary",
                    f'The approved text of {u.label} contains a paragraph identical to the chapter heading '
                    f'"{p.text}", so chapter boundaries in the manuscript cannot be located reliably. '
                    "Make each heading unique (e.g. include the chapter number).",
                    chapter=u.label, protected=u.protected, source=f"{u.source_name}, {p.location}",
                    chapter_numbers=[u.number]))
    if ambiguous:
        result.findings += whole_text_check(units, actual, name) + hf_differences
        result.compared = True
        return result

    result.findings += Comparer(units, actual, name, search_from).run()
    result.compared = True
    result.detailed = not any(f.kind == "Comparison detail limit" for f in result.findings)
    guard = consistency_guard(units, actual, result.findings)
    if guard:
        result.findings.append(guard)
    result.findings += hf_differences   # after the guard: it compares the chapter text only
    return result


def _header_footer_findings(m, approved: list[str], name: str) -> list[Finding]:
    """Compare each header/footer paragraph with the approved wording. ERROR and NOT_CHECKED
    go straight into the manuscript's findings; the DIFFERENCES are returned."""
    allowed = set(approved)
    unchecked = [where for where, text in m.header_footer if text is None]
    wrong = [(where, text) for where, text in m.header_footer if text is not None and text not in allowed]
    if m.header_footer_unreadable:
        m.findings.append(Finding(ERROR, "Unreadable input", "A header or footer of the manuscript could not "
            "be read, so it could not be compared with the approved wording.", source=name))
    if unchecked:
        m.findings.append(Finding(NOTE, NOT_CHECKED, f"{len(unchecked)} header/footer paragraph(s) hold a "
            "picture, a text box or a field other than page numbers, so they were not compared: "
            + "; ".join(unchecked[:5]) + ("; ..." if len(unchecked) > 5 else "") + ".", source=name))
    if m.paragraphs is not None and not os.path.splitext(name)[1].lower() in (".docx", ".odt"):
        m.findings.append(Finding(NOTE, "Document note", 'The manifest lists approved header and footer '
            'wording ("approved_headers_footers"); this manuscript type has no headers or footers.',
            source=name))
    elif m.header_footer:
        m.findings.append(Finding(NOTE, "Document note", f"{len(m.header_footer) - len(unchecked)} "
            "header/footer paragraph(s) were compared with the approved wording. Which pages show which "
            "header or footer was not checked.", source=name))
    return [Finding(DIFFERENCE, "Header/footer not approved", f'{where}: "{text}" is not in the '
                    'approved header and footer wording ("approved_headers_footers").',
                    manuscript=f"{name}, {where}", actual=excerpt(text)) for where, text in wrong]
