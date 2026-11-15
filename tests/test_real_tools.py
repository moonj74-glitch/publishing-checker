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


if __name__ == "__main__":
    unittest.main()
