"""Synthetic final-file checks against 3634c8f. No office application needed to run."""

from publishing_checker.check import PASS, run_check
from .docx_builder import CONTENT_TYPES, DOC_RELS, OFFICE_REL, make_docx, note_part, note_ref, para
from .epub_builder import make_epub, xhtml
from .helpers import BookTestCase


class FinalFiles(BookTestCase):
    def approved(self, *lines, fmt="txt"):
        return self.make_book([("North", list(lines))], protected=(1,), fmt=fmt)

    def test_note_inside_field_instruction(self):
        manifest = self.approved("Placeholder", fmt="docx")
        start = ('<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
                 '<w:r><w:instrText xml:space="preserve"> QUOTE "Second." </w:instrText></w:r>')
        tail = ('<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>Second.</w:t></w:r>'
                '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')
        first = '<w:p><w:r><w:t>First.</w:t></w:r>'
        self.noted("sources/ch1.docx", [first + note_ref(1) + start + tail], 1)
        # The citation slipped into the instruction, outside the displayed result.
        book = self.noted("book.docx", ["North", first + start + note_ref(1) + tail], 1)
        self.assertFalse(run_check(manifest, book).passed)

    def test_merged_away_table_entry(self):
        def row(mode, text):
            return (f'<w:tr><w:tc><w:tcPr><w:vMerge w:val="{mode}"/></w:tcPr>'
                    + para(text) + '</w:tc></w:tr>')

        table = ('<w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="6000"/></w:tblGrid>'
                 + row("restart", "Day") + row("continue", "Night") + '</w:tbl>')
        book = self.write_docx("book.docx", ["North", table])
        self.assertFalse(run_check(self.approved("Day", "Night"), book).passed)

    def test_word_boundary_not_preserved(self):
        # Without xml:space="preserve" this renders as "Nowhere".
        line = '<w:p><w:r><w:t>Now </w:t></w:r><w:r><w:t>here</w:t></w:r></w:p>'
        book = self.write_docx("book.docx", ["North", line])
        self.assertFalse(run_check(self.approved("Now here"), book).passed)

    def test_transparent_epub_chapter(self):
        page = xhtml('<h1>North</h1><p style="opacity:0">The ferry sank.</p>')
        book = self.path("book.epub")
        make_epub(book, [("north.xhtml", page)])
        # At minimum disclose the coverage gap instead of an unrestricted PASS.
        self.assertNotEqual(run_check(self.approved("The ferry sank."), book).status, PASS)

    def test_ten_digit_note_id(self):
        manifest = self.approved("Placeholder", fmt="docx")
        def claim(number):
            return '<w:p><w:r><w:t>The record.</w:t></w:r>' + note_ref(number) + '</w:p>'

        self.noted("sources/ch1.docx", [claim(1)], 1)
        book = self.noted("book.docx", ["North", claim(1234567890)], 1234567890)
        self.assertPass(run_check(manifest, book))

    def noted(self, name, blocks, number):
        path = self.path(name)
        rel = f'<Relationship Id="rId2" Type="{OFFICE_REL}footnotes" Target="footnotes.xml"/>'
        override = ('<Override PartName="/word/footnotes.xml" ContentType="application/'
                    'vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/>')
        make_docx(path, blocks, doc_rels=DOC_RELS.replace("</Relationships>", rel + "</Relationships>"),
                  extra_parts={"word/footnotes.xml": note_part({number: ["The ledger."]}),
                               "[Content_Types].xml": CONTENT_TYPES.replace("</Types>", override + "</Types>")})
        return path
