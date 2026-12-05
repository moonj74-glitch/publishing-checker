"""DOCX reading: supported features compare correctly, lossy ones never PASS."""

import os
import zipfile

from publishing_checker.check import run_check
from publishing_checker.findings import NOTE
from publishing_checker.readers import read_document

from .docx_builder import DEFAULT_STYLES, W_NS, make_docx, para
from .helpers import CHAPTERS, BookTestCase, book_lines

FIRST = "Anna opened the shutters and looked at the grey water."


def replace_first(blocks, xml):
    """Replace the first body paragraph (index 1) with raw XML."""
    blocks = list(blocks)
    blocks[1] = xml
    return blocks


class DocxComparisons(BookTestCase):
    def test_docx_manuscript_against_txt_sources(self):
        manifest = self.make_book()
        doc = self.write_docx("book.docx", [para(t, "Heading1") if t in dict(CHAPTERS) else t
                                            for t in book_lines()])
        self.assertPass(run_check(manifest, doc))

    def test_docx_manuscript_against_docx_sources(self):
        manifest = self.make_book(fmt="docx")
        self.assertPass(run_check(manifest, self.write_docx("book.docx", book_lines())))
        lines = book_lines()
        lines[6] = "“I have come about the lighthouse,” he said!"
        result = run_check(manifest, self.write_docx("changed.docx", lines))
        self.assertDifferences(result, "Changed passage")

    def test_txt_manuscript_against_docx_sources(self):
        manifest = self.make_book(fmt="docx")
        self.assertPass(self.check_txt(book_lines(), manifest))

    def test_inline_elements_that_are_read(self):
        chapters = [(CHAPTERS[0][0], ["See the stem-to stern link text and the result here."])] + CHAPTERS[1:]
        manifest = self.make_book(chapters)
        xml = ('<w:p><w:r><w:t xml:space="preserve">See the stem</w:t><w:noBreakHyphen/><w:t>to</w:t>'
               '<w:br/><w:t>stern </w:t><w:softHyphen/></w:r>'
               '<w:hyperlink><w:r><w:t>link</w:t></w:r></w:hyperlink>'
               '<w:sdt><w:sdtContent><w:r><w:t xml:space="preserve"> text and the </w:t></w:r></w:sdtContent></w:sdt>'
               '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> REF x </w:instrText></w:r>'
               '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>result</w:t></w:r>'
               '<w:r><w:fldChar w:fldCharType="end"/></w:r><w:r><w:t xml:space="preserve"> here.</w:t></w:r></w:p>')
        doc = self.write_docx("book.docx", replace_first(book_lines(chapters), xml))
        result = run_check(manifest, doc)
        self.assertPass(result)
        self.assertTrue(any("field" in f.message for f in result.findings if f.severity == NOTE))

    def test_tables_are_read_in_order_and_noted(self):
        chapters = [(CHAPTERS[0][0], ["Tide", "High", "Time", "Noon"])] + CHAPTERS[1:]
        manifest = self.make_book(chapters)
        table = ("<w:tbl><w:tblPr/><w:tr><w:tc><w:p><w:r><w:t>Tide</w:t></w:r></w:p></w:tc>"
                 "<w:tc><w:p><w:r><w:t>High</w:t></w:r></w:p></w:tc></w:tr>"
                 "<w:tr><w:tc><w:p><w:r><w:t>Time</w:t></w:r></w:p></w:tc>"
                 "<w:tc><w:p><w:r><w:t>Noon</w:t></w:r></w:p></w:tc></w:tr></w:tbl>")
        blocks = [CHAPTERS[0][0], table] + book_lines(chapters)[5:]
        result = run_check(manifest, self.write_docx("book.docx", blocks))
        self.assertPass(result)
        self.assertTrue(any("table" in f.message for f in result.findings if f.severity == NOTE))
        # A changed table cell is a difference, located by table/row/cell.
        blocks[1] = table.replace("Noon", "Midnight")
        result = run_check(manifest, self.write_docx("book2.docx", blocks))
        self.assertDifferences(result, "Changed passage")
        self.assertIn("table 1, row 2, cell 2", [f for f in result.findings if f.kind == "Changed passage"][0].manuscript)


class DocxCannotPass(BookTestCase):
    """Each of these hides or loses text; the result must be ERROR, never PASS."""

    def check_lossy(self, xml, kind, styles=DEFAULT_STYLES):
        manifest = self.make_book()
        path = self.path("book.docx")
        make_docx(path, replace_first(book_lines(), xml), styles)
        result = run_check(manifest, path)
        self.assertIncomplete(result, kind)
        return result

    def test_tracked_insertion_cannot_pass(self):
        # With changes accepted the text would match exactly - still not a pass.
        xml = ('<w:p><w:r><w:t xml:space="preserve">Anna opened </w:t></w:r>'
               '<w:ins w:id="1" w:author="A" w:date="2024-01-01T00:00:00Z"><w:r>'
               '<w:t>the shutters and looked at the grey water.</w:t></w:r></w:ins></w:p>')
        result = self.check_lossy(xml, "Tracked changes")
        self.assertEqual([f for f in result.findings if f.severity == "DIFFERENCE"], [])
        tracked = [f for f in result.findings if f.kind == "Tracked changes"][0]
        self.assertEqual((tracked.source, tracked.manuscript), ("", "book.docx"))  # regression: label

    def test_tracked_deletion_cannot_pass(self):
        xml = (f'<w:p><w:r><w:t>{FIRST}</w:t></w:r><w:del w:id="2" w:author="A" w:date="2024-01-01T00:00:00Z">'
               '<w:r><w:delText> Removed words.</w:delText></w:r></w:del></w:p>')
        self.check_lossy(xml, "Tracked changes")

    def test_formatting_only_tracked_change_cannot_pass(self):
        xml = (f'<w:p><w:r><w:rPr><w:b/><w:rPrChange w:id="3" w:author="A"><w:rPr/></w:rPrChange></w:rPr>'
               f'<w:t>{FIRST}</w:t></w:r></w:p>')
        self.check_lossy(xml, "Tracked changes")

    def test_hidden_text_cannot_pass(self):
        xml = (f'<w:p><w:r><w:t>{FIRST}</w:t></w:r>'
               '<w:r><w:rPr><w:vanish/></w:rPr><w:t xml:space="preserve"> Secret.</w:t></w:r></w:p>')
        self.check_lossy(xml, "Hidden text")

    def test_hidden_character_style_cannot_pass(self):
        styles = DEFAULT_STYLES.replace("</w:styles>",
            '<w:style w:type="character" w:styleId="Secret"><w:rPr><w:vanish/></w:rPr></w:style></w:styles>')
        xml = (f'<w:p><w:r><w:t>{FIRST}</w:t></w:r>'
               '<w:r><w:rPr><w:rStyle w:val="Secret"/></w:rPr><w:t> Secret.</w:t></w:r></w:p>')
        self.check_lossy(xml, "Hidden text", styles)

    def test_text_box_cannot_pass(self):
        xml = (f'<w:p><w:r><w:t>{FIRST}</w:t></w:r><w:r><w:pict><v:shape xmlns:v="urn:schemas-microsoft-com:vml">'
               '<v:textbox><w:txbxContent><w:p><w:r><w:t>Box text</w:t></w:r></w:p></w:txbxContent>'
               '</v:textbox></v:shape></w:pict></w:r></w:p>')
        self.check_lossy(xml, "Unsupported content")

    def test_footnote_cannot_pass(self):
        xml = f'<w:p><w:r><w:t>{FIRST}</w:t></w:r><w:r><w:footnoteReference w:id="1"/></w:r></w:p>'
        self.check_lossy(xml, "Native footnotes/endnotes")

    def test_symbol_cannot_pass(self):
        xml = f'<w:p><w:r><w:t>{FIRST}</w:t><w:sym w:font="Wingdings" w:char="F04A"/></w:r></w:p>'
        self.check_lossy(xml, "Unsupported content")

    def test_direct_numbering_cannot_pass(self):
        xml = (f'<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'
               f'<w:r><w:t>{FIRST}</w:t></w:r></w:p>')
        self.check_lossy(xml, "Automatic numbering")

    def test_style_numbering_cannot_pass(self):
        styles = DEFAULT_STYLES.replace("</w:styles>",
            '<w:style w:type="paragraph" w:styleId="ListPara"><w:pPr><w:numPr><w:numId w:val="4"/></w:numPr>'
            '</w:pPr></w:style><w:style w:type="paragraph" w:styleId="MyList"><w:basedOn w:val="ListPara"/>'
            '</w:style></w:styles>')
        self.check_lossy(para(FIRST, "MyList"), "Automatic numbering", styles)

    def test_unrecognized_element_with_text_cannot_pass(self):
        xml = (f'<w:p><w:r><w:t>{FIRST}</w:t></w:r><x:thing xmlns:x="urn:example">'
               '<w:r><w:t>Unread words.</w:t></w:r></x:thing></w:p>')
        result = self.check_lossy(xml, "Omitted text")
        omitted = [f for f in result.findings if f.kind == "Omitted text"][0]
        self.assertIn("Unread words.", omitted.actual)

    def test_ruby_text_cannot_pass(self):
        xml = (f'<w:p><w:r><w:t>{FIRST}</w:t></w:r><w:r><w:ruby><w:rt><w:r><w:t>kana</w:t></w:r></w:rt>'
               '<w:rubyBase><w:r><w:t>Kanji</w:t></w:r></w:rubyBase></w:ruby></w:r></w:p>')
        self.check_lossy(xml, "Omitted text")


class DocxUnreadable(BookTestCase):
    def test_not_a_zip(self):
        manifest = self.make_book()
        path = self.write_text("book.docx", "this is not a word file")
        self.assertIncomplete(run_check(manifest, path), "Unreadable input", "Check not completed")

    def test_zip_without_document(self):
        manifest = self.make_book()
        path = self.path("book.docx")
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("hello.txt", "hi")
        self.assertIncomplete(run_check(manifest, path), "Unreadable input")

    def test_strict_open_xml_is_read(self):
        # 1.8.0: Strict files are read with the same rules (more in test_strict_and_skip.py).
        manifest = self.make_book()
        path = self.path("book.docx")
        make_docx(path, book_lines())
        with zipfile.ZipFile(path) as zf:
            parts = {n: zf.read(n) for n in zf.namelist()}
        parts["word/document.xml"] = parts["word/document.xml"].replace(
            W_NS.encode(), b"http://purl.oclc.org/ooxml/wordprocessingml/main")
        os.remove(path)
        with zipfile.ZipFile(path, "w") as zf:
            for n, data in parts.items():
                zf.writestr(n, data)
        result = run_check(manifest, path)
        self.assertPass(result)
        self.assertTrue(any("Strict Open XML" in f.message for f in result.findings if f.severity == NOTE))

    def test_corrupt_compressed_data(self):
        # Regression: a damaged deflate stream raised zlib.error (a crash).
        path = self.path("damaged.docx")
        make_docx(path, book_lines())
        with zipfile.ZipFile(path) as zf:
            info = zf.getinfo("word/document.xml")
            offset = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra)
        with open(path, "r+b") as fh:
            fh.seek(offset + 5)
            fh.write(b"\xff" * 40)
        r = read_document(path, "damaged.docx")
        self.assertIsNone(r.paragraphs)
        self.assertEqual(r.findings[0].kind, "Unreadable input")

    def test_malformed_xml(self):
        path = self.path("bad.docx")
        make_docx(path, ["<w:p><w:r><w:t>broken</w:r></w:p>"])
        r = read_document(path, "bad.docx")
        self.assertIsNone(r.paragraphs)
        self.assertEqual(r.findings[0].kind, "Unreadable input")
