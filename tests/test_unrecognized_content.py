"""Word content the reader does not recognise must never vanish silently.

- A linked subdocument (w:subDoc) is an ERROR: its text lives in another file.
- Any other unrecognised element, with or without text, at any position
  (body, paragraph, run, table, row, cell, content control, wrapper,
  alternate content), is reported by name as NOT_CHECKED, which turns a
  matching result into PASS (LIMITED COVERAGE).
- Recognition is namespace-aware: elements from other namespaces named
  p, r or t are not treated as Word paragraphs, runs or text.
- Ordinary Word documents keep their previous results.
"""

import json

from publishing_checker.check import run_check
from publishing_checker.readers import NOT_CHECKED

from .docx_builder import DOC_RELS, make_docx, para
from .helpers import CHAPTERS, BookTestCase, book_lines

X = 'xmlns:x="urn:example:foreign"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
MC = 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
W14 = 'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"'
SUBDOC_RELS = DOC_RELS.replace("</Relationships>", (
    '<Relationship Id="rId7" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
    'subDocument" Target="file:///C:/Books/Chapter4.docx" TargetMode="External"/></Relationships>'))
SUBDOC = f'<w:p><w:subDoc {R} r:id="rId7"/></w:p>'


def cell(text):
    return f"<w:tc><w:tcPr/><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:tc>"


class Base(BookTestCase):
    def setUp(self):
        super().setUp()
        self.manifest = self.make_book()

    def check(self, extra_blocks, at=4, **kw):
        """The approved book as .docx, with extra blocks inserted inside chapter 1."""
        lines = book_lines()
        lines[at:at] = extra_blocks
        path = self.path("book.docx")
        make_docx(path, lines, **kw)
        return run_check(self.manifest, path)

    def unrecognised(self, result):
        return " | ".join(f.message for f in result.findings
                          if f.kind == NOT_CHECKED and "does not recognise" in f.message)


class LinkedSubdocument(Base):
    def test_subdocument_in_the_manuscript_is_an_error(self):
        # Regression: v1.3.1 gave an unrestricted PASS for a master document
        # whose linked subdocument text had never been read.
        result = self.check([SUBDOC], doc_rels=SUBDOC_RELS)
        self.assertIncomplete(result, "Linked subdocument")
        message = [f.message for f in result.findings if f.kind == "Linked subdocument"][0]
        self.assertIn("cannot pass", message)
        self.assertIn("Unlink", message)                       # tells the user what to do
        self.assertEqual(self.unrecognised(result), "")         # one finding, not two

    def test_subdocument_in_an_approved_source_is_an_error(self):
        self.write_docx("sources/ch2.docx", CHAPTERS[1][1] + [SUBDOC])
        with open(self.manifest, encoding="utf-8") as fh:
            data = json.load(fh)
        data["chapters"][1]["source"] = "sources/ch2.docx"
        self.write_manifest(data)
        self.assertIncomplete(self.check_txt(book_lines(), self.manifest), "Linked subdocument")

    def test_subdocument_with_differences_is_still_an_error(self):
        lines = book_lines()
        lines[2] = "Changed wording."
        lines.insert(4, SUBDOC)
        path = self.path("book.docx")
        make_docx(path, lines, doc_rels=SUBDOC_RELS)
        result = run_check(self.manifest, path)
        self.assertIncomplete(result, "Linked subdocument")
        self.assertIn("Changed passage", self.kinds(result, "DIFFERENCE"))   # differences still listed


class EveryPosition(Base):
    """Regression: v1.3.1 ignored all of these silently (unrestricted PASS)."""

    CASES = {
        "body, foreign element with text": (f"<x:note {X}><x:t>Note text</x:t></x:note>",
                                            "{urn:example:foreign}note between paragraphs, contains text"),
        "body, unknown Word element": ("<w:futureBlock/>", "w:futureBlock between paragraphs"),
        "paragraph, foreign element": (f"<w:p><x:mark {X}/></w:p>", "{urn:example:foreign}mark in a paragraph"),
        "paragraph, newer-Word element": (f"<w:p><w14:future {W14}>Shown words</w14:future></w:p>",
                                          "w14:future in a paragraph, contains text"),
        "run, unknown Word element": ("<w:p><w:r><w:futureRun/></w:r></w:p>", "w:futureRun in a run"),
        "table level": (f'<w:tbl><w:tblPr/><w:tblGrid/><x:group {X}><x:t>Rows</x:t></x:group></w:tbl>',
                        "{urn:example:foreign}group in a table, contains text"),
        "row level": (f'<w:tbl><w:tr><w:trPr/><x:cellgroup {X}/><w:tc><w:p/></w:tc></w:tr></w:tbl>',
                      "{urn:example:foreign}cellgroup in a table row"),
        "cell level": (f'<w:tbl><w:tr><w:tc><w:tcPr/><x:extra {X}>More</x:extra></w:tc></w:tr></w:tbl>',
                       "{urn:example:foreign}extra in a table cell, contains text"),
        "content control between paragraphs": (
            f"<w:sdt><w:sdtPr/><x:extra {X}><x:t>Extra</x:t></x:extra><w:sdtContent/></w:sdt>",
            "{urn:example:foreign}extra in a content control between paragraphs, contains text"),
        "content control in a paragraph": (
            f"<w:p><w:sdt><w:sdtPr/><x:extra {X}/><w:sdtContent/></w:sdt></w:p>",
            "{urn:example:foreign}extra in a content control in a paragraph"),
        "content control around table rows": (
            f'<w:tbl><w:sdt><w:sdtPr/><x:extra {X}/><w:sdtContent/></w:sdt></w:tbl>',
            "{urn:example:foreign}extra in a content control in a table"),
        "custom XML wrapper in a paragraph": (
            f"<w:p><w:customXml><w:customXmlPr/><x:inner {X}/></w:customXml></w:p>",
            "{urn:example:foreign}inner in a paragraph"),
        "alternate content with non-picture content": (
            f'<w:p><w:r><mc:AlternateContent {MC}><mc:Choice Requires="w14"><x:widget {X}/></mc:Choice>'
            "<mc:Fallback><w:pict/></mc:Fallback></mc:AlternateContent></w:r></w:p>",
            "{urn:example:foreign}widget in alternate content in a run"),
    }

    def test_each_position_is_reported_by_name(self):
        for name, (xml, expected) in self.CASES.items():
            with self.subTest(name):
                result = self.check([xml])
                self.assertEqual(result.status, "PASS (LIMITED COVERAGE)", self.unrecognised(result))
                self.assertEqual(result.exit_code, 0)
                self.assertIn(expected, self.unrecognised(result))

    def test_same_in_an_approved_source(self):
        xml = f"<w:p><x:mark {X}/></w:p>"
        self.write_docx("sources/ch3.docx", CHAPTERS[2][1] + [xml])
        with open(self.manifest, encoding="utf-8") as fh:
            data = json.load(fh)
        data["chapters"][2]["source"] = "sources/ch3.docx"
        self.write_manifest(data)
        result = self.check_txt(book_lines(), self.manifest)
        self.assertEqual(result.status, "PASS (LIMITED COVERAGE)")
        self.assertIn("{urn:example:foreign}mark in a paragraph", self.unrecognised(result))


class NamespaceCollisions(Base):
    def test_foreign_p_r_t_are_not_read_as_word_text(self):
        # If these were taken for Word paragraphs/runs/text, the extra words
        # would be compared and give DIFFERENCES; if ignored silently, PASS.
        cases = {
            "p": (f"<x:p {X}><x:r><x:t>Extra words</x:t></x:r></x:p>", "{urn:example:foreign}p between paragraphs"),
            "r": (f"<w:p><x:r {X}><x:t>Extra words</x:t></x:r></w:p>", "{urn:example:foreign}r in a paragraph"),
            "t": (f"<w:p><w:r><x:t {X}>Extra words</x:t></w:r></w:p>", "{urn:example:foreign}t in a run"),
        }
        for name, (xml, expected) in cases.items():
            with self.subTest(name):
                result = self.check([xml])
                self.assertEqual(result.status, "PASS (LIMITED COVERAGE)")
                self.assertIn(expected + ", contains text", self.unrecognised(result))

    def test_unknown_wrapper_does_not_hide_word_text_inside_it(self):
        # A foreign wrapper around a real Word paragraph: the wrapper is named,
        # and the Word text inside it is reported as omitted (ERROR), not dropped.
        result = self.check([f"<x:wrap {X}><w:p><w:r><w:t>Wrapped words</w:t></w:r></w:p></x:wrap>"])
        self.assertIncomplete(result, "Omitted text")
        self.assertIn("{urn:example:foreign}wrap between paragraphs, contains text", self.unrecognised(result))
        omitted = [f for f in result.findings if f.kind == "Omitted text"][0]
        self.assertIn("Wrapped words", omitted.actual)


class MixedResults(Base):
    def test_unrecognised_content_with_a_difference_is_differences(self):
        lines = book_lines()
        lines[2] = "Changed wording."
        lines.insert(4, f"<w:p><x:mark {X}/></w:p>")
        path = self.path("book.docx")
        make_docx(path, lines)
        result = run_check(self.manifest, path)
        self.assertDifferences(result, "Changed passage")
        self.assertIn("{urn:example:foreign}mark", self.unrecognised(result))

    def test_unrecognised_content_with_an_error_is_error(self):
        tracked = ('<w:p><w:ins w:id="1" w:author="A"><w:r><w:t>New.</w:t></w:r></w:ins></w:p>')
        result = self.check([f"<w:p><x:mark {X}/></w:p>", tracked])
        self.assertIncomplete(result, "Tracked changes")


class OrdinaryDocuments(Base):
    """Normal Word output keeps its result: no unrecognised-content note."""

    def word_like(self):
        """Elements Word itself writes around ordinary text."""
        lines = book_lines()
        lines[0] = (f'<w:p {W14} w14:paraId="1A2B3C4D" w14:textId="77777777" w:rsidR="00AB12CD">'
                    '<w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:bookmarkStart w:id="0" w:name="_GoBack"/>'
                    f'<w:r><w:rPr><w14:ligatures w14:val="standard"/></w:rPr><w:t>{lines[0]}</w:t></w:r>'
                    '<w:bookmarkEnd w:id="0"/></w:p>')
        lines[1] = ('<w:p><w:permStart w:id="1" w:edGrp="everyone"/><w:proofErr w:type="spellStart"/>'
                    f'<w:r><w:lastRenderedPageBreak/><w:t>{lines[1]}</w:t></w:r><w:proofErr w:type="spellEnd"/>'
                    '<w:permEnd w:id="1"/><w:commentRangeStart w:id="5"/><w:commentRangeEnd w:id="5"/></w:p>')
        lines[2] = (f'<w:p><w:smartTag w:uri="urn:x" w:element="place"><w:smartTagPr/><w:r><w:t>{lines[2]}</w:t>'
                    '</w:r></w:smartTag></w:p>')
        lines[5] = (f'<w:p><w:fldSimple w:instr=" QUOTE x "><w:fldData>AAA=</w:fldData><w:r><w:t>{lines[5]}'
                    '</w:t></w:r></w:fldSimple></w:p>')
        lines[6] = (f'<w:sdt><w:sdtPr><w:alias w:val="Quote"/></w:sdtPr><w:sdtEndPr/><w:sdtContent>'
                    f'{para(lines[6])}</w:sdtContent></w:sdt>')
        lines[7] = (f'<w:p><w:customXml w:element="speech"><w:customXmlPr/><w:r><w:t>{lines[7]}</w:t></w:r>'
                    '</w:customXml></w:p>')
        return lines

    def test_word_metadata_is_recognised(self):
        path = self.path("book.docx")
        make_docx(path, self.word_like())
        result = run_check(self.manifest, path)
        self.assertEqual(self.unrecognised(result), "")
        self.assertPass(result)

    def test_table_metadata_is_recognised(self):
        chapters = [(CHAPTERS[0][0], ["A", "B"])] + CHAPTERS[1:]
        manifest = self.make_book(chapters)
        table = ('<w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="100"/></w:tblGrid><w:bookmarkStart w:id="2" '
                 'w:name="t"/><w:tr><w:tblPrEx/><w:trPr/>' + cell("A") + '</w:tr><w:sdt><w:sdtPr/><w:sdtContent>'
                 '<w:tr>' + cell("B") + '</w:tr></w:sdtContent></w:sdt><w:bookmarkEnd w:id="2"/></w:tbl>')
        lines = book_lines(chapters)
        lines[1:3] = [table]
        path = self.path("book.docx")
        make_docx(path, lines)
        result = run_check(manifest, path)
        self.assertEqual(self.unrecognised(result), "")
        self.assertPass(result)

    def test_picture_in_alternate_content_is_reported_once(self):
        picture = (f'<w:p><w:r><mc:AlternateContent {MC}><mc:Choice Requires="wps"><w:drawing/></mc:Choice>'
                   "<mc:Fallback><w:pict/></mc:Fallback></mc:AlternateContent></w:r></w:p>")
        result = self.check([picture])
        self.assertEqual(result.status, "PASS (LIMITED COVERAGE)")
        notes = [f.message for f in result.findings if f.kind == NOT_CHECKED]
        self.assertEqual(len(notes), 1)
        self.assertIn("contains 1 picture(s)", notes[0])
