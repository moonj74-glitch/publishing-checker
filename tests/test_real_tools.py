"""Files made by real programs (pandoc and LibreOffice), not imitated by hand.

The files in tests/fixtures/real_tools/ were made from the artificial example
story by tools/make_real_tool_fixtures.py (versions in TOOLS.txt). The tests
only read them; an edited copy is written to a temporary folder.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
import zipfile

from publishing_checker import notes as note_text, readers
from publishing_checker.check import run_check
from publishing_checker.report import render
from publishing_checker.report_view import banner

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE_MANIFEST = os.path.join(REPO, "example", "manifest.json")
FIXTURES = os.path.join(REPO, "tests", "fixtures", "real_tools")


def fixture(name: str) -> str:
    return os.path.join(FIXTURES, name)


class RealToolFiles(unittest.TestCase):
    def check(self, manuscript: str, manifest: str = EXAMPLE_MANIFEST):
        result = run_check(manifest, manuscript)
        return result, render(result)

    def test_clean_files_pass_without_limits(self):
        for name in ("pandoc.docx", "libreoffice.docx", "pandoc-epub2.epub", "libreoffice.epub"):
            with self.subTest(name=name):
                result, text = self.check(fixture(name))
                self.assertEqual(result.status, "PASS", text)
                self.assertEqual(text.rstrip().splitlines()[-1], "RESULT: PASS")

    def test_epub_title_page_is_reported_as_front_matter(self):
        result, text = self.check(fixture("pandoc-epub3-title-page.epub"))
        self.assertEqual(result.status, "DIFFERENCES", text)
        self.assertEqual([(f.kind, f.actual) for f in result.findings], [("Added passage", "The Lighthouse Keeper")])
        self.assertIn("title_page.xhtml", result.findings[0].manuscript)

    def test_curly_quotes_are_differences_labelled_as_style(self):
        result, text = self.check(fixture("pandoc-smart-quotes.docx"))
        self.assertEqual(result.status, "DIFFERENCES", text)
        self.assertEqual(len(result.findings), 8)
        self.assertTrue(all(f.kind == "Changed passage" and f.style_only for f in result.findings))
        self.assertIn("All 8 differences have the same words and differ only in quote marks", text)
        self.assertIn("(quotes/dashes only)", text)
        self.assertIn("all quotes/dashes only", banner(result)[1])
        self.assertEqual(text.rstrip().splitlines()[-1], "RESULT: DIFFERENCES")

    def test_libreoffice_footnotes_match_pandoc_sources(self):
        result, text = self.check(fixture("libreoffice-footnotes.docx"), fixture("footnotes-manifest.json"))
        self.assertEqual(result.status, "PASS", text)
        counts = sorted(f.message.split(". ")[0] for f in result.findings if f.kind == "Document note")
        self.assertEqual(counts, ["footnotes/chapter01.docx: contains 1 footnote",
                                  "footnotes/chapter03.docx: contains 1 footnote",
                                  "libreoffice-footnotes.docx: contains 2 footnotes"])

    def test_changed_word_in_a_real_footnote_is_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            edited = os.path.join(tmp, "edited.docx")
            with zipfile.ZipFile(fixture("libreoffice-footnotes.docx")) as src, \
                    zipfile.ZipFile(edited, "w", zipfile.ZIP_DEFLATED) as dst:
                for info in src.infolist():
                    data = src.read(info)
                    if info.filename == "word/footnotes.xml":
                        self.assertEqual(data.count(b"thirty-one"), 1)
                        data = data.replace(b"thirty-one", b"thirty-two")
                    dst.writestr(info, data)
            manifest_dir = os.path.join(tmp, "book")
            shutil.copytree(os.path.join(FIXTURES, "footnotes"), os.path.join(manifest_dir, "footnotes"))
            shutil.copyfile(fixture("footnotes-manifest.json"), os.path.join(manifest_dir, "manifest.json"))
            result, text = self.check(edited, os.path.join(manifest_dir, "manifest.json"))
        self.assertEqual(result.status, "DIFFERENCES", text)
        changed = [f for f in result.findings if f.kind == "Changed passage"]
        self.assertEqual(len(changed), 1, text)
        self.assertIn("footnote to paragraph", changed[0].manuscript)
        self.assertIn("thirty-[[two]] years", changed[0].actual)
        self.assertEqual(changed[0].details, ['Changed "one" to "two"'])
        self.assertFalse(changed[0].style_only)


class RealToolFeatures(unittest.TestCase):
    """One chapter with a numbered list, a bullet, a picture, a table, a block
    quotation and a footnote (FEATURES in tools/make_real_tool_fixtures.py)."""

    def read(self, name: str):
        result = readers.read_document(fixture(name), name)
        kinds = sorted((f.severity, f.kind) for f in result.findings)
        texts = [note_text.display(p.text) for p in result.paragraphs]
        return kinds, texts

    def test_word_files(self):
        for name in ("features-pandoc.docx", "features-libreoffice.docx"):
            with self.subTest(name=name):
                kinds, texts = self.read(name)
                # Numbering cannot pass; the picture is named; the table and the note are explained.
                self.assertEqual(kinds, [("ERROR", "Automatic numbering"), ("NOTE", "Document note"),
                                                          ("NOTE", "Document note"), ("NOTE", "Not checked")])
                self.assertEqual(texts[:6], ["Chapter One", "A plain paragraph with italic and bold words and a link.",
                                             "First numbered item", "Second numbered item", "A bullet",
                                             "A lighthouse at night"])
                self.assertEqual(texts[6:10], ["Name", "Role", "Mara", "Keeper"])
                self.assertEqual(texts[-2:], ["Text with a footnote.[footnote]", "[footnote text] The note text."])

    def test_pandoc_epub(self):
        kinds, texts = self.read("features-pandoc.epub")
        self.assertEqual(kinds, [("NOTE", "Document note"), ("NOTE", "Document note"),
                                                  ("NOTE", "Not checked"), ("NOTE", "Not checked")])
        self.assertIn("Name", texts)
        self.assertEqual(texts[-2:], ["Text with a footnote.1", "1. The note text."])

    def test_libreoffice_epub_loses_table_header_and_check_reports_it(self):
        # LibreOffice 24.2's EPUB export leaves out the table's header row and the
        # list numbers and bullets: the e-book really does not contain them.
        kinds, texts = self.read("features-libreoffice.epub")
        self.assertNotIn("Name", texts)
        self.assertIn("Mara", texts)
        self.assertEqual(kinds, [("NOTE", "Document note"), ("NOTE", "Document note"),
                                                  ("NOTE", "Not checked")])
        approved = texts[1:6] + ["Name", "Role"] + texts[6:]
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "chapter.txt"), "w", encoding="utf-8") as f:
                f.write("\n\n".join(approved) + "\n")
            with open(os.path.join(tmp, "manifest.json"), "w", encoding="utf-8") as f:
                f.write('{"manifest_version": 1, "sources_include_heading": false, "chapters": '
                        '[{"heading": "Chapter One", "source": "chapter.txt"}]}')
            result = run_check(os.path.join(tmp, "manifest.json"), fixture("features-libreoffice.epub"))
        text = render(result)
        self.assertEqual(result.status, "DIFFERENCES", text)
        missing = [f for f in result.findings if f.kind == "Missing passage"]
        self.assertEqual(len(missing), 1, text)
        self.assertIn("Name", missing[0].expected)
        self.assertEqual(text.rstrip().splitlines()[-1], "RESULT: DIFFERENCES")


class CalibreFiles(unittest.TestCase):
    """Calibre 7.6's default EPUB, converted from pandoc's Word files."""

    def test_story_passes_with_its_generated_cover_named(self):
        result = run_check(EXAMPLE_MANIFEST, fixture("calibre.epub"))
        text = render(result)
        self.assertEqual(result.status, "PASS (LIMITED COVERAGE)", text)
        self.assertEqual([(f.severity, f.kind) for f in result.findings], [("NOTE", "Not checked")])
        self.assertIn("1 picture(s)", result.findings[0].message)
        self.assertEqual(text.rstrip().splitlines()[-1], "RESULT: PASS (LIMITED COVERAGE)")

    def test_features_chapter(self):
        result = readers.read_document(fixture("features-calibre.epub"), "features-calibre.epub")
        kinds = sorted((f.severity, f.kind) for f in result.findings)
        self.assertEqual(kinds, [("NOTE", "Document note"), ("NOTE", "Not checked"), ("NOTE", "Not checked")])
        texts = [p.text for p in result.paragraphs]
        # Calibre writes the bullet as a character (compared) and the numbered list as a list (named).
        self.assertIn("\u2022 A bullet", texts)
        self.assertIn("First numbered item", texts)
        self.assertIn("Name", texts)
        # Its footnote is a plain link and a notes section: compared as ordinary text.
        self.assertIn("Text with a footnote.1", texts)
        self.assertIn("The note text.", texts)


class LibreOfficeWordFeatures(unittest.TestCase):
    """Word features that must never pass silently, in LibreOffice 24.2's own Word markup
    (RISKS in tools/make_real_tool_fixtures.py). Each file has "Chapter One",
    "An ordinary paragraph." and one paragraph with the feature."""

    CASES = {  # name: (findings, text read after the first two paragraphs, result of a check)
        "tracked-insertion": ([("ERROR", "Tracked changes")], ["Before inserted words after."], "ERROR"),
        "tracked-deletion": ([("ERROR", "Tracked changes")], ["Before after."], "ERROR"),
        "hidden-words": ([("ERROR", "Hidden text")], ["Visible text."], "ERROR"),
        "hidden-paragraph": ([("ERROR", "Hidden text")], [], "ERROR"),
        "text-box": ([("ERROR", "Unsupported content"), ("NOTE", "Not checked")], ["Anchor text."], "ERROR"),
        "comment": ([("NOTE", "Not checked")], ["Commented text."], "PASS (LIMITED COVERAGE)"),
        "header": ([("NOTE", "Not checked")], ["Body text."], "PASS (LIMITED COVERAGE)"),
        "endnote": ([("NOTE", "Document note")],
                    ["Text with an endnote.[endnote]", "[endnote text] The endnote text."], "PASS"),
    }

    def test_each_feature(self):
        for name, (findings, texts, status) in self.CASES.items():
            with self.subTest(name=name):
                path = fixture(f"libreoffice-word/{name}.docx")
                read = readers.read_document(path, name)
                self.assertEqual(sorted((f.severity, f.kind) for f in read.findings), findings)
                shown = [note_text.display(p.text) for p in read.paragraphs]
                self.assertEqual(shown, ["Chapter One", "An ordinary paragraph."] + texts)
                # Checked as a manuscript against approved text equal to what was read.
                with tempfile.TemporaryDirectory() as tmp:
                    source = os.path.join(tmp, "chapter.docx")
                    shutil.copyfile(path, source)
                    with open(os.path.join(tmp, "manifest.json"), "w", encoding="utf-8") as f:
                        f.write('{"manifest_version": 1, "sources_include_heading": true, "chapters": '
                                '[{"heading": "Chapter One", "source": "chapter.docx"}]}')
                    result = run_check(os.path.join(tmp, "manifest.json"), path)
                self.assertEqual(result.status, status, render(result))


class LibreOfficeOdtFiles(unittest.TestCase):
    """OpenDocument (.odt) files saved by LibreOffice 24.2 (1.8.0)."""

    def test_story_passes(self):
        result = run_check(EXAMPLE_MANIFEST, fixture("libreoffice.odt"))
        self.assertEqual(result.status, "PASS", render(result))
        self.assertEqual(result.findings, [])

    def test_footnotes_match_the_approved_word_footnotes(self):
        result = run_check(fixture("footnotes-manifest.json"), fixture("libreoffice-footnotes.odt"))
        self.assertEqual(result.status, "PASS", render(result))

    def test_features_chapter_reads_exactly_like_the_word_file(self):
        odt = readers.read_document(fixture("features-libreoffice.odt"), "odt")
        docx = readers.read_document(fixture("features-libreoffice.docx"), "docx")
        self.assertEqual([p.text for p in odt.paragraphs], [p.text for p in docx.paragraphs])
        self.assertEqual(sorted((f.severity, f.kind) for f in odt.findings),
                         sorted((f.severity, f.kind) for f in docx.findings))

    def test_each_risky_feature(self):
        cases = dict(LibreOfficeWordFeatures.CASES)
        cases["text-box"] = ([("ERROR", "Unsupported content")], ["Anchor text."], "ERROR")
        for name, (findings, texts, status) in cases.items():
            with self.subTest(name=name):
                path = fixture(f"libreoffice-odt/{name}.odt")
                read = readers.read_document(path, name)
                self.assertEqual(sorted((f.severity, f.kind) for f in read.findings), findings)
                shown = [note_text.display(p.text) for p in read.paragraphs]
                self.assertEqual(shown, ["Chapter One", "An ordinary paragraph."] + texts)
                with tempfile.TemporaryDirectory() as tmp:
                    shutil.copyfile(path, os.path.join(tmp, "chapter.odt"))
                    with open(os.path.join(tmp, "manifest.json"), "w", encoding="utf-8") as f:
                        f.write('{"manifest_version": 1, "sources_include_heading": true, "chapters": '
                                '[{"heading": "Chapter One", "source": "chapter.odt"}]}')
                    result = run_check(os.path.join(tmp, "manifest.json"), path)
                self.assertEqual(result.status, status, render(result))


if __name__ == "__main__":
    unittest.main()
