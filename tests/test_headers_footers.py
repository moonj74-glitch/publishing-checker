"""Header and footer wording compared with the manifest's "approved_headers_footers" (1.8.0)."""

import json

from publishing_checker import manifest_builder as mb
from publishing_checker.check import run_check
from publishing_checker.readers import NOT_CHECKED

from .docx_builder import DOC_RELS, make_docx
from .epub_builder import book_epub
from .helpers import CHAPTERS, BookTestCase, book_lines
from .odt_builder import make_odt
from .test_docx_coverage import W_NS, field
from .test_odt import body_with

REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
RELS = DOC_RELS.replace("</Relationships>", (
    f'<Relationship Id="rId8" Type="{REL}header" Target="header1.xml"/>'
    f'<Relationship Id="rId9" Type="{REL}footer" Target="footer1.xml"/></Relationships>'))
TITLE = "The Lighthouse Keeper"
SPLIT_TITLE = "<w:r><w:t>The Light</w:t></w:r><w:r><w:t>house Keeper</w:t></w:r>"   # Word splits runs
PAGE_FOOTER = '<w:r><w:t xml:space="preserve">Page </w:t></w:r>' + field("PAGE", "3")
LIMITED = "PASS (LIMITED COVERAGE)"


def part(tag, *paragraphs):
    return f"<w:{tag} {W_NS}>" + "".join(f"<w:p>{p}</w:p>" for p in paragraphs) + f"</w:{tag}>"


def master(header="", footer="", extra=""):
    return (f'<style:master-page style:name="Standard">'
            + (f"<style:header>{header}</style:header>" if header else "")
            + (f"<style:footer>{footer}</style:footer>" if footer else "") + extra + "</style:master-page>")


class Word(BookTestCase):
    def check(self, header=(SPLIT_TITLE,), footer=(PAGE_FOOTER,), approved=(TITLE, "Page"), rels=RELS,
              parts=None):
        extra = {} if approved is None else {"approved_headers_footers": list(approved)}
        manifest = self.make_book(extra=extra)
        path = self.path("book.docx")
        make_docx(path, book_lines(), doc_rels=rels, extra_parts=parts if parts is not None else {
            "word/header1.xml": part("hdr", *header), "word/footer1.xml": part("ftr", *footer)})
        return run_check(manifest, path)

    def messages(self, result, kind=None):
        return " | ".join(f.message for f in result.findings if kind is None or f.kind == kind)

    def test_approved_wording_gives_a_plain_pass(self):
        result = self.check()
        self.assertPass(result)
        self.assertIn("2 header/footer paragraph(s) were compared", self.messages(result))

    def test_without_the_setting_headers_are_only_named(self):
        self.assertEqual(self.check(approved=None).status, LIMITED)

    def test_changed_or_extra_wording_is_a_difference(self):
        for header, words in (("<w:r><w:t>The Lighthouse Keper</w:t></w:r>", "The Lighthouse Keper"),
                              ("<w:r><w:t>The Lighthouse Keeper</w:t></w:r><w:r><w:t>!</w:t></w:r>", "Keeper!")):
            with self.subTest(header):
                result = self.check(header=(header,))
                self.assertDifferences(result, "Header/footer not approved")
                self.assertIn(words, self.messages(result, "Header/footer not approved"))
                self.assertNotIn("Internal consistency check", self.messages(result))

    def test_straight_quotes_do_not_match_curly_approved_wording(self):
        result = self.check(header=("<w:r><w:t>Anna's Book</w:t></w:r>",), approved=("Anna’s Book", "Page"))
        self.assertDifferences(result, "Header/footer not approved")

    def test_no_wording_allows_page_numbers_only(self):
        self.assertPass(self.check(header=(field("PAGE", "1"),), footer=(field("NUMPAGES", "9"),), approved=()))
        self.assertDifferences(self.check(approved=()), "Header/footer not approved")

    def test_tabs_are_spaces_and_tab_stops_are_not_text(self):
        header = ('<w:pPr><w:tabs><w:tab w:val="center" w:pos="4680"/></w:tabs></w:pPr>'
                  "<w:r><w:t>The Lighthouse</w:t></w:r><w:r><w:tab/><w:t>Keeper</w:t></w:r>")
        self.assertPass(self.check(header=(header,)))

    def test_pictures_and_other_fields_are_named_and_the_rest_still_compared(self):
        picture = "<w:r><w:drawing/></w:r>"
        for header in (picture, field("TITLE", TITLE), "<w:r><w:pict/></w:r>"):
            with self.subTest(header):
                result = self.check(header=(header,))
                self.assertEqual(result.status, LIMITED, self.messages(result))
                self.assertIn("not compared", self.messages(result, NOT_CHECKED))
        result = self.check(header=(picture, "<w:r><w:t>Wrong words</w:t></w:r>"))
        self.assertDifferences(result, "Header/footer not approved")

    def test_hidden_words_and_tracked_changes_are_not_compared(self):
        for header in ('<w:r><w:t xml:space="preserve">The Lighthouse </w:t></w:r>'
                       '<w:r><w:rPr><w:vanish/></w:rPr><w:t>Keeper</w:t></w:r>',
                       '<w:r><w:t>The Lighthouse Keeper</w:t></w:r><w:ins w:id="1" w:author="A"><w:r>'
                       "<w:t>!</w:t></w:r></w:ins>",
                       '<w:r><w:t>The Lighthouse Keeper</w:t></w:r><w:del w:id="1" w:author="A"><w:r>'
                       "<w:delText>!</w:delText></w:r></w:del>"):
            with self.subTest(header[-40:]):
                result = self.check(header=(header,))
                self.assertEqual(result.status, LIMITED, self.messages(result))

    def test_page_number_fields_must_show_a_number(self):
        self.assertPass(self.check(footer=(PAGE_FOOTER.replace(">3<", ">iv<"),)))
        for footer in (PAGE_FOOTER.replace(">3<", ">Reunion<"),
                       '<w:fldSimple w:instr=" PAGE "><w:r><w:t>Reunion</w:t></w:r></w:fldSimple>'):
            with self.subTest(footer[-50:]):
                self.assertEqual(self.check(footer=(footer,)).status, LIMITED)

    def test_an_unreadable_header_part_is_an_error(self):
        result = self.check(parts={"word/footer1.xml": part("ftr", PAGE_FOOTER)})   # header1.xml missing
        self.assertIncomplete(result, "Unreadable input")


class LibreOffice(BookTestCase):
    def check(self, master_xml, approved=(TITLE, "Page")):
        manifest = self.make_book(extra={"approved_headers_footers": list(approved)})
        path = self.path("book.odt")
        make_odt(path, body=body_with(), master=master_xml)
        return run_check(manifest, path)

    PAGE = '<text:p>Page <text:page-number text:select-page="current">7</text:page-number></text:p>'

    def test_approved_wording_passes_and_a_change_differs(self):
        good = master('<text:p>The <text:span text:style-name="T1">Lighthouse</text:span> Keeper</text:p>', self.PAGE)
        self.assertPass(self.check(good))
        self.assertDifferences(self.check(good.replace("Keeper", "Keepr")), "Header/footer not approved")

    def test_left_and_first_page_variants_are_compared(self):
        for variant in ("header-left", "header-first", "footer-left", "footer-first"):
            with self.subTest(variant):
                xml = master(f"<text:p>{TITLE}</text:p>", self.PAGE,
                             f"<style:{variant}><text:p>Something else</text:p></style:{variant}>")
                self.assertDifferences(self.check(xml), "Header/footer not approved")

    def test_hidden_header_is_not_shown_so_not_compared(self):
        xml = ('<style:master-page style:name="Standard"><style:header style:display="false"><text:p>Old '
               "words</text:p></style:header></style:master-page>")
        self.assertPass(self.check(xml))

    def test_words_hidden_by_a_style_are_not_compared(self):
        hidden = '<style:style style:name="H" style:family="{}"><style:text-properties text:display="none"/></style:style>'
        for family, header in (("text", '<text:p>The Lighthouse <text:span text:style-name="H">Keeper</text:span></text:p>'),
                               ("paragraph", '<text:p text:style-name="H">The Lighthouse Keeper</text:p>')):
            with self.subTest(family):
                manifest = self.make_book(extra={"approved_headers_footers": [TITLE, "The Lighthouse", "Page"]})
                path = self.path(f"{family}.odt")
                make_odt(path, body=body_with(), styles=hidden.format(family), master=master(header, self.PAGE))
                result = run_check(manifest, path)
                self.assertEqual(result.status, LIMITED, [f.message for f in result.findings])

    def test_page_number_must_show_a_number_and_page_frames_are_named(self):
        self.assertEqual(self.check(master(f"<text:p>{TITLE}</text:p>", self.PAGE.replace(">7<", ">Reunion<"))).status,
                         LIMITED)
        frame = '<draw:frame draw:name="F"><draw:text-box><text:p>Reunion</text:p></draw:text-box></draw:frame>'
        result = self.check(master(f"<text:p>{TITLE}</text:p>{frame}", self.PAGE))
        self.assertEqual(result.status, LIMITED, [f.message for f in result.findings])

    def test_title_field_or_picture_is_named(self):
        for header in ("<text:p><text:title>The Lighthouse Keeper</text:title></text:p>",
                       '<text:p><draw:frame draw:name="P"><draw:image xlink:href="Pictures/a.png"/></draw:frame></text:p>'):
            with self.subTest(header[:30]):
                result = self.check(master(header, self.PAGE))
                self.assertEqual(result.status, LIMITED, [f.message for f in result.findings])


class Settings(BookTestCase):
    def test_text_and_epub_manuscripts_say_they_have_no_headers(self):
        manifest = self.make_book(extra={"approved_headers_footers": [TITLE]})
        result = self.check_txt(book_lines(), manifest)
        self.assertPass(result)
        self.assertIn("no headers or footers", " ".join(f.message for f in result.findings))
        path = self.path("book.epub")
        book_epub(path, CHAPTERS)
        self.assertPass(run_check(manifest, path))

    def test_bad_settings_are_manifest_errors(self):
        for value in (TITLE, [""], [3], [TITLE, TITLE + " "], None):
            with self.subTest(value):
                manifest = self.make_book(extra={"approved_headers_footers": value})   # None: JSON null
                self.assertIncomplete(run_check(manifest, self.path("x.txt")), "Manifest problem")

    def test_the_manifest_editor_keeps_the_list_even_when_empty(self):
        for value in ([TITLE, "Page"], []):
            with self.subTest(value):
                manifest = self.make_book(extra={"approved_headers_footers": value})
                draft, problems = mb.load_draft(manifest)
                self.assertEqual(problems, [])
                self.assertEqual(json.loads(mb.to_json(draft, manifest))["approved_headers_footers"], value)

