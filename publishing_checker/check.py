"""Run a complete check: manifest -> sources -> manuscript -> findings."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from .compare import Comparer, Unit, consistency_guard, excerpt, whole_text_check
from .findings import DIFFERENCE, ERROR, Finding
from .manifest import Manifest, load_manifest
from .readers import read_document

PASS = "PASS"
DIFFERENCES = "DIFFERENCES"
INCOMPLETE = "ERROR"
EXIT_CODES = {PASS: 0, DIFFERENCES: 1, INCOMPLETE: 2}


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

    @property
    def status(self) -> str:
        if any(f.severity == ERROR for f in self.findings):
            return INCOMPLETE
        if any(f.severity == DIFFERENCE for f in self.findings):
            return DIFFERENCES
        if not self.compared:  # never PASS unless a comparison really ran
            return INCOMPLETE
        return PASS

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


def run_check(manifest_path: str, manuscript_path: str) -> CheckResult:
    manifest_path = os.path.abspath(manifest_path)
    manuscript_path = os.path.abspath(manuscript_path)
    manifest, findings = load_manifest(manifest_path)
    result = CheckResult(manifest_path, manuscript_path, manifest, list(findings))
    if manifest is None:
        return result

    headings = {c.heading for c in manifest.chapters}
    units: list[Unit] = []
    fatal = False

    front_body = []
    if manifest.front_matter_path:
        r = read_document(manifest.front_matter_path, manifest.front_matter_source, manifest.txt_paragraph_breaks)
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
        r = read_document(ch.path, ch.source, manifest.txt_paragraph_breaks)
        for f in r.findings:
            f.chapter_numbers = [ch.number]
        result.findings += r.findings
        if r.paragraphs is None:
            fatal = True
            continue
        body = r.paragraphs
        starts_with_heading = body[0].text == ch.heading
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
        units.append(Unit(ch.number, label, ch.heading, ch.source, ch.protected, body))

    if any(_same_file(manuscript_path, p) for p in manifest.input_paths()):
        result.findings.append(Finding(ERROR, "Invalid input",
            "The assembled manuscript is the manifest or one of the approved source files. "
            "Choose the assembled manuscript file."))
        fatal = True

    name = os.path.basename(manuscript_path)
    m = read_document(manuscript_path, name, manifest.txt_paragraph_breaks)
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
        result.findings += whole_text_check(units, actual, name)
        result.compared = True
        return result

    result.findings += Comparer(units, actual, name, search_from).run()
    result.compared = True
    result.detailed = True
    guard = consistency_guard(units, actual, result.findings)
    if guard:
        result.findings.append(guard)
    return result
