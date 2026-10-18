"""Audit of every route to PASS: each scenario states the only acceptable result.

ERROR       - the check could not be completed reliably (never a pass)
DIFFERENCES - the manuscript text does not match the approved text
PASS        - matches; listed notes name content the check does not cover
"""

import json
import os

from publishing_checker.check import run_check
from publishing_checker.report import render

from .docx_builder import DOC_RELS, make_docx
from .helpers import CHAPTERS, BookTestCase, book_lines

W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
HEADER_RELS = DOC_RELS.replace("</Relationships>", (
    '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/header" Target="header1.xml"/></Relationships>'))


class RoutesToPass(BookTestCase):
    def setUp(self):
        super().setUp()
        self.manifest = self.make_book()

    def docx(self, blocks, **kw):
        path = self.path("book.docx")
        make_docx(path, blocks, **kw)
        return run_check(self.manifest, path)

    def txt(self, lines):
        return self.check_txt(lines, self.manifest)

    def assertResult(self, result, status, *kinds):
        found = {f.kind for f in result.findings}
        self.assertEqual(result.status, status, render(result))
        for k in kinds:
            self.assertIn(k, found)

    # ---------------------------------------------------- inputs: ERROR
    def test_missing_source(self):
        os.remove(self.path("sources", "ch3.txt"))
        self.assertResult(self.txt(book_lines()), "ERROR", "Unreadable input", "Check not completed")

    def test_unreadable_source(self):
        with open(self.path("sources", "ch1.txt"), "wb") as fh:
            fh.write("Café".encode("cp1252"))
        self.assertResult(self.txt(book_lines()), "ERROR", "Unreadable input")

    def test_missing_front_matter_source(self):
        manifest = self.make_book(extra={"front_matter_source": "sources/front.txt"})
        self.assertResult(self.check_txt(book_lines(), manifest), "ERROR", "Unreadable input")

    def test_source_with_tracked_changes(self):
        self.write_docx("sources/ch2.docx", [
            '<w:p><w:r><w:t>At noon a stranger knocked at the door.</w:t></w:r><w:del w:id="1" '
            'w:author="A"><w:r><w:delText> Loudly.</w:delText></w:r></w:del></w:p>'] + CHAPTERS[1][1][1:])
        with open(self.manifest, encoding="utf-8") as fh:
            data = json.load(fh)
        data["chapters"][1]["source"] = "sources/ch2.docx"
        self.write_manifest(data)
        self.assertResult(self.txt(book_lines()), "ERROR", "Tracked changes")

    def test_manuscript_incomplete_extraction(self):
        lines = book_lines()
        lines[1] = (f'<w:p><w:r><w:t>{lines[1]}</w:t></w:r><x:unknown xmlns:x="urn:x">'
                    '<w:r><w:t>Unread words.</w:t></w:r></x:unknown></w:p>')
        self.assertResult(self.docx(lines), "ERROR", "Omitted text")

    def test_manuscript_with_footnote(self):
        lines = book_lines()
        lines[1] = f'<w:p><w:r><w:t>{lines[1]}</w:t></w:r><w:r><w:footnoteReference w:id="1"/></w:r></w:p>'
        self.assertResult(self.docx(lines), "ERROR", "Native footnotes/endnotes")

    # ------------------------------------------------ text: DIFFERENCES
    def test_omitted_chapter(self):
        self.assertResult(self.txt(book_lines(order=[0, 2])), "DIFFERENCES", "Missing chapter")

    def test_duplicated_chapter(self):
        self.assertResult(self.txt(book_lines(order=[0, 1, 1, 2])), "DIFFERENCES", "Duplicated chapter")

    def test_reordered_chapters(self):
        self.assertResult(self.txt(book_lines(order=[1, 0, 2])), "DIFFERENCES", "Wrong chapter order")

    def test_reordered_paragraphs_inside_chapter(self):
        lines = book_lines()
        lines[1], lines[2] = lines[2], lines[1]
        self.assertEqual(self.txt(lines).status, "DIFFERENCES")

    def test_changed_front_matter(self):
        self.write_paragraphs("sources/front.txt", ["THE BOOK", "For my sister."])
        manifest = self.make_book(extra={"front_matter_source": "sources/front.txt"})
        result = self.check_txt(["THE BOOK", "For my brother."] + book_lines(), manifest)
        self.assertResult(result, "DIFFERENCES", "Changed passage")
        result = self.check_txt(book_lines(), manifest)             # front matter left out
        self.assertResult(result, "DIFFERENCES", "Missing passage")

    def test_text_outside_any_chapter(self):
        self.assertResult(self.txt(["Preface."] + book_lines()), "DIFFERENCES", "Added passage")
        self.assertResult(self.txt(book_lines() + ["Afterword."]), "DIFFERENCES", "Added passage")

    def test_duplicated_paragraph(self):
        lines = book_lines()
        lines.insert(2, lines[1])
        self.assertResult(self.txt(lines), "DIFFERENCES", "Duplicated passage")

    # ------------------------------- PASS, with explicit coverage notes
    def uncovered(self, result):
        text = render(result)
        self.assertIn("Not covered by this PASS", text)
        return text

    def test_header_text_is_named_not_silently_passed(self):
        header = f'<w:hdr {W_NS}><w:p><w:r><w:t>RUNNING HEAD</w:t></w:r></w:p></w:hdr>'
        result = self.docx(book_lines(), doc_rels=HEADER_RELS, extra_parts={"word/header1.xml": header})
        self.assertResult(result, "PASS (LIMITED COVERAGE)")
        self.assertEqual(result.exit_code, 0)
        self.assertIn("headers and footers are not checked", self.uncovered(result))

    def test_symbol_font_is_named(self):
        lines = book_lines()
        lines[1] = (f'<w:p><w:r><w:rPr><w:rFonts w:ascii="Wingdings" w:hAnsi="Wingdings"/></w:rPr>'
                    f'<w:t>{lines[1]}</w:t></w:r></w:p>')
        result = self.docx(lines)
        self.assertResult(result, "PASS (LIMITED COVERAGE)")
        self.assertIn("symbol font(s) (Wingdings)", self.uncovered(result))

    def test_image_is_named(self):
        lines = book_lines()
        lines[1] = f'<w:p><w:r><w:t>{lines[1]}</w:t></w:r><w:r><w:drawing/></w:r></w:p>'
        result = self.docx(lines)
        self.assertResult(result, "PASS (LIMITED COVERAGE)")
        self.assertIn("including any text inside them", self.uncovered(result))

    def test_table_layout_is_not_compared_but_named(self):
        # Table cells are read in reading order; table structure is not compared.
        lines = book_lines()
        cells = "".join(f"<w:tc><w:p><w:r><w:t>{t}</w:t></w:r></w:p></w:tc>" for t in lines[1:4])
        lines[1:4] = [f"<w:tbl><w:tr>{cells}</w:tr></w:tbl>"]
        result = self.docx(lines)
        self.assertResult(result, "PASS")                  # table text is compared: full PASS
        text = render(result)
        self.assertNotIn("Not covered by this PASS", text)
        self.assertIn("Compared, with caveats:", text)
        self.assertIn("table(s)", text)

    # ------------------------------ PASS by documented normalization only
    def test_documented_equivalences(self):
        lines = book_lines()
        lines[1] = lines[1].replace(" ", " ", 2)                # non-breaking spaces
        lines[2] = "  " + lines[2].replace(" ", "\t", 1) + "  "     # tab, outer spaces
        self.assertResult(self.txt(lines), "PASS")
        blocks = book_lines()
        blocks[1:1] = ["<w:p/>", "<w:p/>"]                            # empty paragraphs
        self.assertResult(self.docx(blocks), "PASS")

    def test_differences_not_normalized(self):
        for old, new in (("door.", "door"), ("Anna", "anna"), ("“", '"'), ("At noon", "At  noon‍")):
            with self.subTest(change=new):
                lines = [line.replace(old, new) for line in book_lines()]
                self.assertNotEqual(lines, book_lines())
                self.assertEqual(self.txt(lines).status, "DIFFERENCES")
