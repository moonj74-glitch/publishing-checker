"""Result wording, machine-readable result lines, input fingerprints and
changes to input files during or after a check."""

import contextlib
import hashlib
import io
import os
from unittest import mock

from publishing_checker import check, cli
from publishing_checker.check import changed_inputs, run_check
from publishing_checker.report import render

from .helpers import CHAPTERS, BookTestCase, book_lines

DRAWING = "<w:r><w:drawing/></w:r>"


def run_cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(args))
    return code, out.getvalue(), err.getvalue()


def sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


class ResultWording(BookTestCase):
    def test_full_pass_wording_and_last_line(self):
        result = self.check_txt(book_lines())
        raw = render(result)
        text = " ".join(raw.split())                                # the report wraps long lines
        self.assertEqual(result.status, "PASS")
        self.assertTrue(raw.rstrip().endswith("\nRESULT: PASS"))
        self.assertIn("supported manuscript text matches the approved sources", text)
        self.assertIn("after the documented normalization", text)
        self.assertIn("does not certify formatting or layout, factual accuracy", text)
        self.assertIn("right source versions, or readiness for publication", text)

    def test_limited_coverage_pass(self):
        manifest = self.make_book()
        lines = book_lines()
        lines[1] = f"<w:p><w:r><w:t>{lines[1]}</w:t></w:r>{DRAWING}</w:p>"
        path = self.write_docx("book.docx", lines)
        code, out, _ = run_cli(manifest, path)
        self.assertEqual(code, 0)                                   # compatible exit status
        self.assertTrue(out.rstrip().endswith("\nRESULT: PASS (LIMITED COVERAGE)"))
        self.assertIn("RESULT: PASS (LIMITED COVERAGE) - the supported text matches, but some content", out)
        self.assertIn("Not covered by this PASS (present in the files, not checked):", out)
        self.assertIn("text matches", out.split("CHAPTER OVERVIEW")[1])

    def test_limited_coverage_from_an_approved_source(self):
        manifest = self.make_book()
        self.write_docx("sources/ch1.docx", [f"<w:p><w:r><w:t>{CHAPTERS[0][1][0]}</w:t></w:r>{DRAWING}</w:p>"]
                        + CHAPTERS[0][1][1:])
        with open(manifest, encoding="utf-8") as fh:
            text = fh.read().replace("sources/ch1.txt", "sources/ch1.docx")
        self.write_text("manifest.json", text)
        self.assertEqual(self.check_txt(book_lines(), manifest).status, "PASS (LIMITED COVERAGE)")

    def test_ordinary_note_paragraphs_are_compared_normally(self):
        # Notes typed as normal paragraphs are text like any other (native Word
        # footnotes/endnotes are compared too since 1.6.0: tests/test_notes.py).
        chapters = [(CHAPTERS[0][0], CHAPTERS[0][1] + ["Notes", "1. See the harbour records, 1890."])] + CHAPTERS[1:]
        manifest = self.make_book(chapters)
        self.assertPass(self.check_txt(book_lines(chapters), manifest))
        lines = book_lines(chapters)
        lines[lines.index("1. See the harbour records, 1890.")] = "1. See the harbour records, 1891."
        self.assertDifferences(self.check_txt(lines, manifest), "Changed passage")
        doc = self.write_docx("book.docx", book_lines(chapters))
        self.assertPass(run_check(manifest, doc))

    def test_native_footnote_without_its_note_text_names_the_problem(self):
        manifest = self.make_book()
        lines = book_lines()
        lines[1] = f'<w:p><w:r><w:t>{lines[1]}</w:t></w:r><w:r><w:footnoteReference w:id="1"/></w:r></w:p>'
        result = run_check(manifest, self.write_docx("book.docx", lines))
        self.assertIncomplete(result, "Native footnotes/endnotes")
        message = [f for f in result.findings if f.kind == "Native footnotes/endnotes"][0].message
        self.assertIn("refers to footnote 1, but the file has no footnote text with that number", message)


class Fingerprints(BookTestCase):
    def test_report_lists_every_input_with_its_sha256(self):
        manifest = self.make_book()
        book = self.write_paragraphs("book.txt", book_lines())
        result = run_check(manifest, book)
        files = [manifest] + [self.path("sources", f"ch{n}.txt") for n in (1, 2, 3)] + [book]
        self.assertEqual([rec.path for rec in result.inputs], files)
        self.assertEqual([rec.sha256 for rec in result.inputs], [sha256(f) for f in files])
        text = render(result)
        for f in files:
            self.assertIn(f"SHA-256 {sha256(f)}", text)
        self.assertEqual(changed_inputs(result), [])

    def test_changes_after_the_check_are_detected(self):
        manifest = self.make_book()
        book = self.write_paragraphs("book.txt", book_lines())
        result = run_check(manifest, book)
        with open(manifest, "a", encoding="utf-8") as fh:
            fh.write("\n")
        os.remove(self.path("sources", "ch3.txt"))
        self.assertEqual([rec.display for rec in changed_inputs(result)], ["manifest.json", "sources/ch3.txt"])

    def test_change_during_the_check_is_an_error(self):
        manifest = self.make_book()
        book = self.write_paragraphs("book.txt", book_lines())
        real = check.read_document

        def read_then_edit(path, *args, **kw):
            result = real(path, *args, **kw)
            if path.endswith("ch2.txt"):          # chapter 1 was already read; now edit it
                with open(self.path("sources", "ch1.txt"), "a", encoding="utf-8") as fh:
                    fh.write("\nInserted mid-check.\n")
            return result
        with mock.patch.object(check, "read_document", side_effect=read_then_edit):
            result = run_check(manifest, book)
        self.assertIncomplete(result, "Input changed during the check")
        self.assertIn("sources/ch1.txt", [f for f in result.findings
                                          if f.kind == "Input changed during the check"][0].message)

    def test_cli_refuses_to_save_after_inputs_change(self):
        manifest = self.make_book()
        book = self.write_paragraphs("book.txt", book_lines())
        real = check.run_check

        def check_then_edit(*args):
            result = real(*args)
            with open(book, "a", encoding="utf-8") as fh:
                fh.write("\nEdited between the check and the save.\n")
            return result
        target = self.path("report.txt")
        with mock.patch.object(check, "run_check", side_effect=check_then_edit):
            code, _, err = run_cli(manifest, book, "--save-report", target)
        self.assertEqual(code, 2)
        self.assertIn("REPORT NOT SAVED", err)
        self.assertIn("book.txt", err)
        self.assertFalse(os.path.exists(target))
