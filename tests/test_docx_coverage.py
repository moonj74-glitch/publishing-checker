"""Coverage notes must be accurate in both directions: content that is not
checked is always reported, but ordinary Word furniture (a page-number
footer, an unused template style, Word's duplicate compatibility copies) must
not turn every manuscript into PASS (LIMITED COVERAGE)."""

from publishing_checker.check import run_check
from publishing_checker.readers import NOT_CHECKED, read_document

from .docx_builder import DEFAULT_STYLES, DOC_RELS, make_docx, para
from .helpers import BookTestCase, book_lines

W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
MC_NS = 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
FOOTER_RELS = DOC_RELS.replace("</Relationships>", (
    '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/footer" Target="footer1.xml"/></Relationships>'))


def field(code, result):
    return (f'<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> {code} </w:instrText></w:r>'
            f'<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>{result}</w:t></w:r>'
            f'<w:r><w:fldChar w:fldCharType="end"/></w:r>')


def footer(paragraph_xml):
    return f"<w:ftr {W_NS}><w:p>{paragraph_xml}</w:p></w:ftr>"


def alternate(choice, fallback):
    return (f"<w:r><mc:AlternateContent {MC_NS}><mc:Choice Requires=\"wps\">{choice}</mc:Choice>"
            f"<mc:Fallback>{fallback}</mc:Fallback></mc:AlternateContent></w:r>")


class CoverageNotes(BookTestCase):
    def notes(self, blocks, **kw):
        path = self.path("m.docx")
        make_docx(path, blocks, **kw)
        return [f.message for f in read_document(path, "m.docx").findings if f.kind == NOT_CHECKED]

    def with_first(self, inner):
        lines = book_lines()
        lines[1] = f"<w:p><w:r><w:t>{lines[1]}</w:t></w:r>{inner}</w:p>"
        return lines

    # ------------------------------------------------- headers and footers
    def test_page_number_footer_is_not_reported(self):
        # Regression: v1.3.0 reported a page-number-only footer as unchecked text
        # ('e.g. "1"'), making nearly every real manuscript LIMITED COVERAGE.
        for footer_xml in (footer(field("PAGE", "1")),
                           footer('<w:fldSimple w:instr=" PAGE "><w:r><w:t>7</w:t></w:r></w:fldSimple>'),
                           footer(field('STYLEREF "Heading 1"', "Chapter 1: Morning"))):
            with self.subTest(footer_xml=footer_xml[-60:]):
                self.assertEqual(self.notes(book_lines(), doc_rels=FOOTER_RELS,
                                            extra_parts={"word/footer1.xml": footer_xml}), [])

    def test_typed_header_or_footer_text_is_still_reported(self):
        for footer_xml in (footer("<w:r><w:t>THE LIGHTHOUSE KEEPER</w:t></w:r>"),
                           footer("<w:r><w:t xml:space=\"preserve\">Page </w:t></w:r>" + field("PAGE", "3"))):
            with self.subTest(footer_xml=footer_xml[-60:]):
                notes = self.notes(book_lines(), doc_rels=FOOTER_RELS, extra_parts={"word/footer1.xml": footer_xml})
                self.assertEqual(len(notes), 1)
                self.assertIn("header/footer", notes[0])

    def test_page_number_footer_still_gives_full_pass(self):
        manifest = self.make_book()
        path = self.path("book.docx")
        make_docx(path, book_lines(), doc_rels=FOOTER_RELS,
                  extra_parts={"word/footer1.xml": footer(field("PAGE", "1"))})
        self.assertEqual(run_check(manifest, path).status, "PASS")

    # ------------------------------------------------------- symbol fonts
    def test_unused_symbol_font_style_is_not_reported(self):
        # Regression: a Wingdings style defined in the template but applied to no
        # text was reported, giving LIMITED COVERAGE for every file using it.
        styles = DEFAULT_STYLES.replace("</w:styles>", (
            '<w:style w:type="character" w:styleId="Tick"><w:rPr><w:rFonts w:ascii="Wingdings" '
            'w:hAnsi="Wingdings"/></w:rPr></w:style></w:styles>'))
        self.assertEqual(self.notes(book_lines(), styles_xml=styles), [])

    def test_symbol_font_on_text_is_reported_however_applied(self):
        tick = ('<w:style w:type="character" w:styleId="Tick"><w:rPr><w:rFonts w:ascii="Wingdings"/>'
                '</w:rPr></w:style>')
        sym_para = ('<w:style w:type="paragraph" w:styleId="SymPara"><w:basedOn w:val="Normal"/><w:rPr>'
                    '<w:rFonts w:hAnsi="Symbol"/></w:rPr></w:style>')
        defaults = ('<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Webdings"/></w:rPr>'
                    '</w:rPrDefault></w:docDefaults>')
        cases = {
            "direct": (self.with_first('<w:r><w:rPr><w:rFonts w:ascii="Wingdings"/></w:rPr><w:t>J</w:t></w:r>'),
                       DEFAULT_STYLES, "Wingdings"),
            "character style": (self.with_first('<w:r><w:rPr><w:rStyle w:val="Tick"/></w:rPr><w:t>J</w:t></w:r>'),
                                DEFAULT_STYLES.replace("</w:styles>", tick + "</w:styles>"), "Wingdings"),
            "paragraph style": ([para(book_lines()[0], "SymPara")] + book_lines()[1:],
                                DEFAULT_STYLES.replace("</w:styles>", sym_para + "</w:styles>"), "Symbol"),
            "document defaults": (book_lines(), DEFAULT_STYLES.replace("<w:style ", defaults + "<w:style ", 1),
                                  "Webdings"),
        }
        for name, (blocks, styles, font) in cases.items():
            with self.subTest(name):
                notes = self.notes(blocks, styles_xml=styles)
                self.assertEqual(len(notes), 1, notes)
                self.assertIn(f"symbol font(s) ({font})", notes[0])

    def test_symbol_font_on_a_run_without_text_is_not_reported(self):
        blocks = self.with_first('<w:r><w:rPr><w:rFonts w:ascii="Wingdings"/></w:rPr></w:r>')
        self.assertEqual(self.notes(blocks), [])

    # ---------------------------------------------- Word's duplicate copies
    def test_alternate_content_is_counted_once(self):
        # Regression: one picture (drawing + VML fallback copy) was reported as two.
        blocks = self.with_first(alternate("<w:drawing/>", "<w:pict/>"))
        notes = self.notes(blocks)
        self.assertEqual(len(notes), 1)
        self.assertIn("contains 1 picture(s)", notes[0])

    def test_fallback_only_content_is_still_counted(self):
        blocks = self.with_first(alternate("", "<w:pict/>"))
        notes = self.notes(blocks)
        self.assertIn("contains 1 picture(s)", notes[0])

    def test_text_box_in_alternate_content_is_one_error(self):
        box = '<w:txbxContent><w:p><w:r><w:t>Box text</w:t></w:r></w:p></w:txbxContent>'
        path = self.path("m.docx")
        make_docx(path, self.with_first(alternate(f"<w:drawing>{box}</w:drawing>", f"<w:pict>{box}</w:pict>")))
        errors = [f.message for f in read_document(path, "m.docx").findings if f.severity == "ERROR"]
        self.assertEqual(len(errors), 1)
        self.assertIn("contains 1 text box(es)", errors[0])
