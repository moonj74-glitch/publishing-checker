"""1.8.0: Word files saved as "Strict Open XML", and e-book pages the manifest leaves out."""

import json
import os
import shutil
import tempfile
import zipfile

from publishing_checker import manifest_builder as mb
from publishing_checker import notes as note_text
from publishing_checker.check import run_check
from publishing_checker.findings import ERROR, NOTE
from publishing_checker.manifest import load_manifest
from publishing_checker.readers import NOT_CHECKED, read_document

from .docx_builder import make_docx, make_docx_with_notes, note_ref, para, to_strict
from .epub_builder import book_epub, make_epub, paras, xhtml
from .helpers import CHAPTERS, BookTestCase, book_lines

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL = os.path.join(REPO, "tests", "fixtures", "real_tools")
EXAMPLE_MANIFEST = os.path.join(REPO, "example", "manifest.json")
STRICT_NOTE = "Strict Open XML"


def strict_note(result) -> bool:
    return any(f.severity == NOTE and STRICT_NOTE in f.message for f in result.findings)


def without_strict_note(findings):
    return [(f.severity, f.kind) for f in findings if STRICT_NOTE not in f.message]


class StrictWordFiles(BookTestCase):
    def strict(self, blocks, name="book.docx", **notes):
        plain = self.path("plain-" + name)
        if notes:
            make_docx_with_notes(plain, blocks, **notes)
        else:
            make_docx(plain, blocks)
        path = self.path(name)
        to_strict(plain, path)
        return path

    def test_strict_book_passes_and_says_how_it_was_read(self):
        result = run_check(self.make_book(), self.strict(book_lines()))
        self.assertPass(result)
        self.assertTrue(strict_note(result), [f.message for f in result.findings])

    def test_strict_change_is_found(self):
        lines = book_lines()
        lines[2] = "The ferry was early again."
        self.assertDifferences(run_check(self.make_book(), self.strict(lines)), "Changed passage")

    def test_strict_sources_are_read_too(self):
        manifest = self.make_book(fmt="docx")
        for n in (1, 2, 3):
            source = self.path("sources", f"ch{n}.docx")
            shutil.move(source, source + ".tmp")
            to_strict(source + ".tmp", source)
            os.remove(source + ".tmp")
        self.assertPass(run_check(manifest, self.write_docx("book.docx", book_lines())))

    def test_strict_hidden_text_cannot_pass(self):
        lines = book_lines()
        lines[2] = ('<w:p><w:r><w:t>The ferry was late again.</w:t></w:r>'
                    '<w:r><w:rPr><w:vanish/></w:rPr><w:t> Secret.</w:t></w:r></w:p>')
        self.assertIncomplete(run_check(self.make_book(), self.strict(lines)), "Hidden text")

    def test_strict_tracked_change_cannot_pass(self):
        lines = book_lines()
        lines[2] = ('<w:p><w:r><w:t xml:space="preserve">The ferry was </w:t></w:r>'
                    '<w:ins w:id="1" w:author="A" w:date="2024-01-01T00:00:00Z"><w:r><w:t xml:space="preserve">very </w:t>'
                    '</w:r></w:ins><w:r><w:t>late again.</w:t></w:r></w:p>')
        self.assertIncomplete(run_check(self.make_book(), self.strict(lines)), "Tracked changes")

    def test_strict_footnotes_read_like_ordinary_ones(self):
        blocks = ["Chapter 1: Morning", f'<w:p><w:r><w:t>Text with a note.</w:t></w:r>{note_ref(1)}</w:p>']
        plain = self.path("plain.docx")
        make_docx_with_notes(plain, blocks, footnotes={1: ["The note text."]})
        strict = self.path("strict.docx")
        to_strict(plain, strict)
        a, b = read_document(plain, "plain.docx"), read_document(strict, "strict.docx")
        self.assertEqual([p.text for p in a.paragraphs], [p.text for p in b.paragraphs])
        self.assertIn("The note text.", note_text.display(b.paragraphs[-1].text))
        self.assertEqual(without_strict_note(a.findings), without_strict_note(b.findings))

    def test_other_strict_namespaces_are_never_read_as_word_text(self):
        lines = book_lines()
        lines[2] = ('<w:p><w:r><w:t>The ferry was late again.</w:t></w:r>'
                    '<c:chart xmlns:c="http://purl.oclc.org/ooxml/drawingml/chart"><c:t>Chart words</c:t></c:chart></w:p>')
        result = run_check(self.make_book(), self.strict(lines))
        self.assertNotEqual(result.status, "PASS", [f.message for f in result.findings])
        self.assertTrue(any(f.severity in (ERROR, NOTE) and f.kind in (NOT_CHECKED, "Omitted text",
                                                                        "Unsupported content")
                            for f in result.findings), [f.kind for f in result.findings])

    def test_same_attribute_in_both_spellings_is_refused(self):
        lines = book_lines()
        lines[2] = ('<w:p xmlns:s="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                    'w:rsidR="1" s:rsidR="2"><w:r><w:t>The ferry was late again.</w:t></w:r></w:p>')
        self.assertIncomplete(run_check(self.make_book(), self.strict(lines)), "Unreadable input")

    def test_real_word_files_give_the_same_result_when_strict(self):
        cases = [("libreoffice.docx", EXAMPLE_MANIFEST),
                 ("libreoffice-footnotes.docx", os.path.join(REAL, "footnotes-manifest.json")),
                 ("features-libreoffice.docx", None)]
        cases += [(f"libreoffice-word/{n}", None) for n in sorted(os.listdir(os.path.join(REAL, "libreoffice-word")))]
        for name, manifest in cases:
            with self.subTest(name=name):
                strict = self.path(os.path.basename(name))
                to_strict(os.path.join(REAL, name), strict)
                a = read_document(os.path.join(REAL, name), "a")
                b = read_document(strict, "b")
                self.assertEqual([p.text for p in a.paragraphs], [p.text for p in b.paragraphs])
                self.assertEqual(sorted(without_strict_note(a.findings)), sorted(without_strict_note(b.findings)))
                self.assertTrue(strict_note(b))
                if manifest:
                    self.assertEqual(run_check(manifest, strict).status, "PASS")


class EpubLeftOutPages(BookTestCase):
    FRONT = ["The Lighthouse Keeper", "Copyright 2024. All rights reserved."]

    def epub(self, name="book.epub", **kw):
        path = self.path(name)
        book_epub(path, CHAPTERS, front=self.FRONT, **kw)
        return path

    def test_without_the_setting_front_page_is_reported(self):
        self.assertDifferences(run_check(self.make_book(), self.epub()), "Added passage")

    def test_left_out_page_gives_limited_coverage_never_full_pass(self):
        for name in ("front.xhtml", "OEBPS/front.xhtml"):
            with self.subTest(name=name):
                manifest = self.make_book(extra={"epub_skip_documents": [name]})
                result = run_check(manifest, self.epub())
                self.assertEqual(result.status, "PASS (LIMITED COVERAGE)", [f.message for f in result.findings])
                self.assertEqual(result.exit_code, 0)
                skipped = [f for f in result.findings if f.kind == NOT_CHECKED]
                self.assertEqual(len(skipped), 1)
                self.assertIn("front.xhtml", skipped[0].message)
                self.assertIn("was not compared", skipped[0].message)

    def test_chapter_text_is_still_compared(self):
        manifest = self.make_book(extra={"epub_skip_documents": ["front.xhtml"]})
        path = self.path("changed.epub")
        changed = [(h, list(b)) for h, b in CHAPTERS]
        changed[0][1][1] = "The ferry was early again."
        book_epub(path, changed, front=self.FRONT)
        self.assertDifferences(run_check(manifest, path), "Changed passage")

    def test_leaving_out_a_chapter_is_reported_as_missing(self):
        manifest = self.make_book(extra={"epub_skip_documents": ["front.xhtml", "chapter02.xhtml"]})
        self.assertDifferences(run_check(manifest, self.epub()), "Missing chapter")

    def test_unknown_name_stops_the_check(self):
        manifest = self.make_book(extra={"epub_skip_documents": ["cover.xhtml"]})
        result = run_check(manifest, self.epub())
        self.assertIncomplete(result, "Unreadable input")
        self.assertIn("cover.xhtml", " ".join(f.message for f in result.findings))

    def test_ambiguous_name_stops_the_check(self):
        path = self.path("two.epub")
        docs = [("a/front.xhtml", xhtml(paras(self.FRONT))), ("b/front.xhtml", xhtml(paras(["More."])))]
        docs += [(f"chapter{n:02}.xhtml", xhtml(f"<h1>{h}</h1>" + paras(b))) for n, (h, b) in enumerate(CHAPTERS, 1)]
        make_epub(path, docs)
        manifest = self.make_book(extra={"epub_skip_documents": ["front.xhtml"]})
        result = run_check(manifest, path)
        self.assertIncomplete(result, "Unreadable input")
        self.assertIn("more than one", " ".join(f.message for f in result.findings))
        manifest = self.make_book(extra={"epub_skip_documents": ["a/front.xhtml", "b/front.xhtml"]})
        self.assertEqual(run_check(manifest, path).status, "PASS (LIMITED COVERAGE)")

    def test_two_names_for_one_page_stop_the_check(self):
        manifest = self.make_book(extra={"epub_skip_documents": ["front.xhtml", "OEBPS/front.xhtml"]})
        self.assertIncomplete(run_check(manifest, self.epub()), "Unreadable input")

    def test_setting_on_a_word_manuscript_is_named_and_ignored(self):
        manifest = self.make_book(extra={"epub_skip_documents": ["front.xhtml"]})
        result = run_check(manifest, self.write_docx("book.docx", book_lines()))
        self.assertPass(result)
        self.assertTrue(any("not an EPUB" in f.message for f in result.findings if f.severity == NOTE))

    def test_manifest_validation(self):
        bad = {
            "not a list": "front.xhtml",
            "not strings": [1],
            "absolute": ["/front.xhtml"],
            "parent": ["../front.xhtml"],
            "empty": [" "],
            "control": ["front\n.xhtml"],
            "twice": ["front.xhtml", "front.xhtml"],
            "twice via backslash": ["text\\front.xhtml", "text/front.xhtml"],
            "too many": [f"p{n}.xhtml" for n in range(101)],
        }
        for label, value in bad.items():
            with self.subTest(label):
                manifest = self.make_book(extra={"epub_skip_documents": value})
                loaded, findings = load_manifest(manifest)
                self.assertIsNone(loaded)
                self.assertTrue(any("epub_skip_documents" in f.message for f in findings),
                                [f.message for f in findings])
        manifest = self.make_book(extra={"epub_skip_documents": ["text\\front.xhtml", "copyright.xhtml"]})
        loaded, _ = load_manifest(manifest)
        self.assertEqual(loaded.epub_skip_documents, ("text/front.xhtml", "copyright.xhtml"))

    def test_older_manifests_are_unchanged(self):
        loaded, _ = load_manifest(self.make_book())
        self.assertEqual(loaded.epub_skip_documents, ())


class EditorLeftOutPages(BookTestCase):
    def test_parse_names(self):
        self.assertEqual(mb.parse_epub_skip(" cover.xhtml, ,text\\title.xhtml,"), ["cover.xhtml", "text/title.xhtml"])
        self.assertEqual(mb.parse_epub_skip(""), [])

    def test_round_trip_and_problems(self):
        manifest = self.make_book(extra={"epub_skip_documents": ["cover.xhtml", "title.xhtml"]})
        draft, problems = mb.load_draft(manifest)
        self.assertEqual(problems, [])
        self.assertEqual(draft.epub_skip, ["cover.xhtml", "title.xhtml"])
        data = json.loads(mb.to_json(draft, manifest))
        self.assertEqual(data["epub_skip_documents"], ["cover.xhtml", "title.xhtml"])
        draft.epub_skip = []
        self.assertNotIn("epub_skip_documents", json.loads(mb.to_json(draft, manifest)))
        for names, expected in ((["../x.xhtml"], "is not a file name"), (["a.xhtml", "a.xhtml"], "listed twice"),
                                ([f"p{n}.xhtml" for n in range(101)], "at most 100")):
            draft.epub_skip = names
            self.assertTrue(any(expected in p for p in mb.problems(draft, manifest)), names)
            with self.assertRaises(ValueError):
                mb.to_json(draft, manifest)


if __name__ == "__main__":
    import unittest
    unittest.main()
