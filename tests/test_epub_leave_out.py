"""E-book pages left out by name (1.8.0): the manifest's "epub_leave_out" list."""

import json

from publishing_checker import manifest_builder as mb
from publishing_checker.check import run_check
from publishing_checker.findings import ERROR
from publishing_checker.readers import NOT_CHECKED

from .epub_builder import make_epub, paras, xhtml
from .helpers import CHAPTERS, BookTestCase
from .test_epub import chapter_docs

COVER = ("cover.xhtml", xhtml(paras(["The Test Book", "A novel"])))
RIGHTS = ("copyright.xhtml", xhtml(paras(["Copyright 2026 A. Writer. All rights reserved."])))
LIMITED = "PASS (LIMITED COVERAGE)"


class LeaveOut(BookTestCase):
    def book(self, docs, leave_out=None, name="book.epub"):
        manifest = self.make_book(extra=None if leave_out is None else {"epub_leave_out": leave_out})
        path = self.path(name)
        make_epub(path, docs)
        return run_check(manifest, path)

    def messages(self, result, severity=None):
        return " | ".join(f.message for f in result.findings if severity is None or f.severity == severity)

    def test_cover_and_copyright_pages_are_left_out_and_named(self):
        docs = [COVER, RIGHTS] + chapter_docs()
        self.assertDifferences(self.book(docs, name="plain.epub"))          # without the list
        result = self.book(docs, ["cover.xhtml", "copyright.xhtml"])
        self.assertEqual(result.status, LIMITED, self.messages(result))     # never a plain PASS
        self.assertEqual(result.exit_code, 0)
        note = next(f.message for f in result.findings if f.kind == NOT_CHECKED and "left out" in f.message)
        self.assertIn("cover.xhtml (5 words)", note)
        self.assertIn("copyright.xhtml (7 words)", note)

    def test_full_and_package_paths_work_and_an_ambiguous_name_is_an_error(self):
        docs = [("Text/cover.xhtml", COVER[1]), ("Extra/cover.xhtml", RIGHTS[1])] + chapter_docs()
        for names in (["Text/cover.xhtml", "Extra/cover.xhtml"],
                      ["OEBPS/Text/cover.xhtml", "OEBPS/Extra/cover.xhtml"]):
            with self.subTest(names):
                self.assertEqual(self.book(docs, names).status, LIMITED)
        result = self.book(docs, ["cover.xhtml"])
        self.assertIncomplete(result, "Manifest problem")
        self.assertIn("matches more than one page", self.messages(result, ERROR))

    def test_a_misspelt_or_stale_name_is_an_error(self):
        docs = [COVER] + chapter_docs()
        for page in ("Cover.xhtml", "cover", "colophon.xhtml"):
            with self.subTest(page):
                result = self.book(docs, [page])
                self.assertIncomplete(result, "Manifest problem")
                self.assertIn("is not a page in this e-book's reading order", self.messages(result, ERROR))

    def test_one_page_named_twice_is_an_error(self):
        result = self.book([COVER] + chapter_docs(), ["cover.xhtml", "OEBPS/cover.xhtml"])
        self.assertIncomplete(result, "Manifest problem")
        self.assertIn("name the same page", self.messages(result, ERROR))

    def test_a_chapter_page_cannot_be_left_out(self):
        result = self.book([COVER] + chapter_docs(), ["cover.xhtml", "chapter02.xhtml"])
        self.assertIncomplete(result, "Manifest problem")
        self.assertIn("chapter02.xhtml contains approved chapter text", self.messages(result, ERROR))

    def test_a_left_out_page_is_still_checked_for_hidden_text(self):
        hidden = ("cover.xhtml", xhtml('<p>The Test Book</p><p style="display:none">Secret words</p>'))
        self.assertIncomplete(self.book([hidden] + chapter_docs(), ["cover.xhtml"]), "Hidden text")

    def test_a_left_out_contents_page_gives_no_contents_note(self):
        toc = ("nav.xhtml", xhtml('<nav epub:type="toc"><ol>'
                                  + "".join(f"<li>{h}</li>" for h, _ in CHAPTERS) + "</ol></nav>"))
        result = self.book([toc] + chapter_docs(), ["nav.xhtml"])
        self.assertEqual(result.status, LIMITED, self.messages(result))
        self.assertNotIn("contents page", self.messages(result))

    def test_bad_settings_are_manifest_errors(self):
        for value in ("cover.xhtml", [""], [3], ["cover.xhtml", "cover.xhtml"], ["a\tb.xhtml"]):
            with self.subTest(value):
                manifest = self.make_book(extra={"epub_leave_out": value})
                self.assertIncomplete(run_check(manifest, self.path("missing.epub")), "Manifest problem")

    def test_a_manuscript_that_is_not_an_epub_is_checked_as_usual(self):
        manifest = self.make_book(extra={"epub_leave_out": ["cover.xhtml"]})
        result = self.check_txt([line for h, body in CHAPTERS for line in [h] + body], manifest)
        self.assertPass(result)
        self.assertIn("nothing was left out", self.messages(result))

    def test_the_manifest_editor_keeps_the_list(self):
        manifest = self.make_book(extra={"epub_leave_out": ["cover.xhtml", "Text/copyright.xhtml"]})
        draft, problems = mb.load_draft(manifest)
        self.assertEqual(problems, [])
        saved = json.loads(mb.to_json(draft, manifest))
        self.assertEqual(saved["epub_leave_out"], ["cover.xhtml", "Text/copyright.xhtml"])
        self.assertNotIn("epub_leave_out", json.loads(mb.to_json(mb.Draft(chapters=draft.chapters), manifest)))
