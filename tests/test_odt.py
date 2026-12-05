"""OpenDocument text files (.odt, version 1.8.0): read with the same rules as Word files."""

from __future__ import annotations

from publishing_checker.check import run_check
from publishing_checker.findings import ERROR, NOTE
from publishing_checker.readers import NOT_CHECKED, read_document

from .docx_builder import make_docx_with_notes, note_ref
from .helpers import CHAPTERS, BookTestCase, book_lines
from .odt_builder import book_odt, content_xml, h, make_odt, p, styles_xml

HIDE_TEXT = ('<style:style style:name="Hide" style:family="text">'
             '<style:text-properties text:display="none"/></style:style>')
HIDE_PARA = ('<style:style style:name="Secret" style:family="paragraph">'
             '<style:text-properties text:display="none"/></style:style>'
             '<style:style style:name="P1" style:family="paragraph" style:parent-style-name="Secret"/>')


def with_body(extra: str, chapter: int = 1, *, before: bool = False) -> str:
    """The test book as office:text, with raw markup added to one chapter."""
    out = []
    for n, (heading, paras) in enumerate(CHAPTERS, start=1):
        out.append(h(heading))
        if n == chapter and before:
            out.append(extra)
        out += [p(t) for t in paras]
        if n == chapter and not before:
            out.append(extra)
    return "".join(out)


class OdtBase(BookTestCase):
    def odt(self, body: str, name: str = "book.odt", **kw) -> str:
        path = self.path(name)
        make_odt(path, body, **kw)
        return path

    def read(self, body: str, **kw):
        return read_document(self.odt(body, **kw), "book.odt")

    def kinds_of(self, result, severity):
        return [f.kind for f in result.findings if f.severity == severity]


class OdtCompared(OdtBase):
    def test_matching_odt_manuscript_passes_against_txt_and_docx_sources(self):
        for fmt in ("txt", "docx"):
            with self.subTest(fmt):
                manifest = self.make_book(fmt=fmt)
                path = self.path(f"book-{fmt}.odt")
                book_odt(path, CHAPTERS)
                self.assertPass(run_check(manifest, path))

    def test_odt_sources_with_txt_manuscript(self):
        entries = []
        for n, (heading, paras) in enumerate(CHAPTERS, start=1):
            make_odt(self.path(f"ch{n}.odt"), "".join(p(t) for t in paras))
            entries.append({"heading": heading, "source": f"ch{n}.odt", "protected": False})
        manifest = self.write_manifest({"manifest_version": 1, "sources_include_heading": False,
                                        "chapters": entries})
        self.assertPass(run_check(manifest, self.write_paragraphs("book.txt", book_lines())))

    def test_changed_word_is_a_difference(self):
        chapters = [CHAPTERS[0], (CHAPTERS[1][0], ["At noon a stranger knocked at the gate."]
                                  + CHAPTERS[1][1][1:]), CHAPTERS[2]]
        path = self.path("book.odt")
        book_odt(path, chapters)
        self.assertDifferences(run_check(self.make_book(), path), "Changed passage")

    def test_spans_links_spaces_tabs_and_line_breaks(self):
        r = self.read('<text:p>One <text:span text:style-name="T1">two</text:span><text:s text:c="3"/>'
                      '<text:a xlink:href="https://example.com">three</text:a><text:tab/>four'
                      '<text:line-break/>five<text:soft-page-break/><text:bookmark text:name="b"/></text:p>')
        self.assertEqual([x.text for x in r.paragraphs], ["One two three four five"])
        self.assertEqual(r.findings, [])

    def test_xml_layout_whitespace_is_one_space(self):
        r = self.read("<text:p>Alpha\n   beta</text:p>\n  <text:p>Gamma</text:p>")
        self.assertEqual([x.text for x in r.paragraphs], ["Alpha beta", "Gamma"])

    def test_table_read_in_order_with_note(self):
        body = ('<table:table><table:table-column table:number-columns-repeated="2"/>'
                '<table:table-header-rows><table:table-row><table:table-cell><text:p>Name</text:p>'
                '</table:table-cell><table:table-cell><text:p>Role</text:p></table:table-cell>'
                '</table:table-row></table:table-header-rows><table:table-row><table:table-cell>'
                '<text:p>Mara</text:p></table:table-cell><table:covered-table-cell/></table:table-row>'
                '</table:table>')
        r = self.read(body)
        self.assertEqual([x.text for x in r.paragraphs], ["Name", "Role", "Mara"])
        self.assertIn("table 1, row 2, cell 1", r.paragraphs[2].location)
        self.assertEqual(self.kinds_of(r, NOTE), ["Document note"])

    def test_fields_are_compared_as_last_saved(self):
        r = self.read('<text:p>Saved on <text:date text:date-value="2026-01-01">1 January 2026</text:date>, '
                      'page <text:page-number text:select-page="current">4</text:page-number>.</text:p>')
        self.assertEqual(r.paragraphs[0].text, "Saved on 1 January 2026, page 4.")
        self.assertTrue(any("field(s)" in f.message for f in r.findings if f.severity == NOTE))
        self.assertEqual(self.kinds_of(r, ERROR), [])

    def test_table_of_contents_body_is_read_and_its_template_is_not_text(self):
        body = ('<text:table-of-content text:name="Contents"><text:table-of-content-source text:outline-level="2">'
                '<text:index-title-template>Contents</text:index-title-template>'
                '<text:table-of-content-entry-template text:outline-level="1"><text:index-entry-text/>'
                '</text:table-of-content-entry-template></text:table-of-content-source><text:index-body>'
                '<text:index-title text:name="t"><text:p>Contents</text:p></text:index-title>'
                '<text:p>Chapter 1: Morning<text:tab/>1</text:p></text:index-body></text:table-of-content>'
                + p("Body."))
        r = self.read(body)
        self.assertEqual([x.text for x in r.paragraphs], ["Contents", "Chapter 1: Morning 1", "Body."])
        self.assertEqual(self.kinds_of(r, ERROR), [])
        self.assertTrue(any("table(s) of contents" in f.message for f in r.findings))

    def test_sections_are_read_in_place(self):
        r = self.read('<text:section text:name="S1">' + p("Inside.") + "</text:section>" + p("After."))
        self.assertEqual([x.text for x in r.paragraphs], ["Inside.", "After."])


class OdtNotes(OdtBase):
    def test_footnote_matches_word_native_footnote(self):
        heading, paras = CHAPTERS[0]
        entries = []
        for n, (head, body) in enumerate(CHAPTERS, start=1):
            blocks = list(body)
            notes = None
            if n == 1:
                blocks[0] = (f'<w:p><w:r><w:t xml:space="preserve">{body[0]}</w:t></w:r>{note_ref(1)}</w:p>')
                notes = {1: ["A note about the shutters."]}
            make_docx_with_notes(self.path(f"ch{n}.docx"), blocks, footnotes=notes or {})
            entries.append({"heading": head, "source": f"ch{n}.docx", "protected": False})
        manifest = self.write_manifest({"manifest_version": 1, "sources_include_heading": False,
                                        "chapters": entries})
        note = ('<text:note text:id="ftn1" text:note-class="footnote"><text:note-citation>7</text:note-citation>'
                '<text:note-body><text:p>{}</text:p></text:note-body></text:note>')
        for text, status in (("A note about the shutters.", "PASS"), ("A note about the windows.", "DIFFERENCES")):
            with self.subTest(text):
                body = with_body("", 1).replace(
                    p(paras[0]), f"<text:p>{paras[0]}{note.format(text)}</text:p>", 1)
                result = run_check(manifest, self.odt(body))
                self.assertEqual(result.status, status, [f.message for f in result.findings])

    def test_endnote_and_note_number_not_compared(self):
        r = self.read('<text:p>Text.<text:note text:note-class="endnote"><text:note-citation>iv</text:note-citation>'
                      '<text:note-body><text:p>The endnote.</text:p><text:p>Second part.</text:p></text:note-body>'
                      '</text:note></text:p>')
        self.assertEqual([x.location for x in r.paragraphs],
                         ["paragraph 1", "endnote to paragraph 1, part 1 of 2", "endnote to paragraph 1, part 2 of 2"])
        self.assertNotIn("iv", " ".join(x.text for x in r.paragraphs))
        self.assertEqual(self.kinds_of(r, ERROR), [])

    def test_note_inside_a_note_is_an_error(self):
        r = self.read('<text:p>Text.<text:note text:note-class="footnote"><text:note-citation>1</text:note-citation>'
                      '<text:note-body><text:p>Outer.<text:note text:note-class="footnote"><text:note-body>'
                      '<text:p>Inner.</text:p></text:note-body></text:note></text:p></text:note-body></text:note>'
                      '</text:p>')
        self.assertIn("Native footnotes/endnotes", self.kinds_of(r, ERROR))


class OdtCannotPass(OdtBase):
    def assertError(self, body, kind, **kw):
        r = self.read(body, **kw)
        self.assertIn(kind, self.kinds_of(r, ERROR), [f.message for f in r.findings])
        return r

    def test_tracked_changes(self):
        body = ('<text:tracked-changes><text:changed-region text:id="c1"><text:deletion><office:change-info>'
                '<dc:creator>Ed</dc:creator></office:change-info><text:p>gone words</text:p></text:deletion>'
                '</text:changed-region></text:tracked-changes><text:p>Before <text:change text:change-id="c1"/>'
                ' after.</text:p>')
        r = self.assertError(body, "Tracked changes")
        self.assertNotIn("Omitted text", self.kinds_of(r, ERROR))   # deleted text is reported, not omitted

    def test_hidden_span_style(self):
        r = self.assertError('<text:p>Visible <text:span text:style-name="Hide">secret</text:span>.</text:p>',
                             "Hidden text", automatic_styles=HIDE_TEXT)
        self.assertEqual(r.paragraphs[0].text, "Visible .")

    def test_hidden_paragraph_through_parent_style(self):
        r = self.assertError(p("Shown.") + p("Hidden through its parent style.", "P1"), "Hidden text",
                             styles=styles_xml(HIDE_PARA))
        self.assertEqual([x.text for x in r.paragraphs], ["Shown."])

    def test_hidden_by_default_paragraph_style(self):
        default = ('<style:default-style style:family="paragraph"><style:text-properties text:display="none"/>'
                   '</style:default-style>')
        self.assertError(p("Everything is hidden."), "Hidden text", styles=styles_xml(default))

    def test_hidden_and_conditional_sections(self):
        for attrs in ('text:display="none"', 'text:display="condition" text:condition="ooow:x"'):
            with self.subTest(attrs):
                self.assertError(f'<text:section text:name="S" {attrs}>{p("Hidden.")}</text:section>', "Hidden text")

    def test_hidden_text_and_hidden_paragraph_fields(self):
        self.assertError('<text:p>A<text:hidden-text text:condition="x" text:string-value="secret" '
                         'text:is-hidden="true"/>B</text:p>', "Hidden text")
        self.assertError('<text:p><text:hidden-paragraph text:condition="x" text:is-hidden="true"/>Gone.</text:p>',
                         "Hidden text")

    def test_hidden_field(self):
        self.assertError('<text:p>A <text:variable-set text:name="v" text:display="none">x</text:variable-set>'
                         '</text:p>', "Hidden text")

    def test_lists_are_automatic_numbering(self):
        r = self.assertError('<text:list><text:list-item><text:p>First</text:p></text:list-item>'
                             '<text:list-item><text:p>Second</text:p></text:list-item></text:list>',
                             "Automatic numbering")
        self.assertEqual([x.text for x in r.paragraphs], ["First", "Second"])   # item text still read

    def test_paragraph_style_with_list_style(self):
        style = '<style:style style:name="Num" style:family="paragraph" style:list-style-name="L1"/>'
        self.assertError(p("Numbered by style.", "Num"), "Automatic numbering", styles=styles_xml(style))

    def test_numbered_headings_through_outline_style(self):
        outline = ('<text:outline-style style:name="Outline"><text:outline-level-style text:level="1" '
                   'style:num-format="1" style:num-suffix="."/></text:outline-style>')
        self.assertError(h("Heading") + p("Text."), "Automatic numbering", styles=styles_xml(outline=outline))
        # Unnumbered outline (the usual default): no error.
        r = self.read(h("Heading") + p("Text."))
        self.assertEqual(self.kinds_of(r, ERROR), [])

    def test_cached_heading_number(self):
        self.assertError('<text:h text:outline-level="1"><text:number>1.</text:number>Heading</text:h>',
                         "Automatic numbering")

    def test_text_frame_and_shape_with_text(self):
        self.assertError('<text:p>Anchor <draw:frame text:anchor-type="as-char"><draw:text-box>'
                         '<text:p>Boxed</text:p></draw:text-box></draw:frame> text.</text:p>', "Unsupported content")
        self.assertError('<text:p><draw:custom-shape text:anchor-type="paragraph"><text:p>Shape words</text:p>'
                         '</draw:custom-shape>Text.</text:p>', "Unsupported content")

    def test_equations(self):
        entry = ('<manifest:file-entry manifest:full-path="Object 1/" '
                 'manifest:media-type="application/vnd.oasis.opendocument.formula"/>')
        self.assertError('<text:p>E = <draw:frame><draw:object xlink:href="./Object 1"/></draw:frame></text:p>',
                         "Unsupported content", manifest_entries=entry)
        self.assertError('<text:p>E = <draw:frame><draw:object><math:math><math:mi>x</math:mi></math:math>'
                         '</draw:object></draw:frame></text:p>', "Unsupported content")

    def test_linked_section_is_like_a_subdocument(self):
        self.assertError('<text:section text:name="S"><text:section-source xlink:href="other.odt"/>'
                         + p("Cached.") + "</text:section>", "Linked subdocument")

    def test_text_outside_any_paragraph_is_omitted_text(self):
        r = self.assertError(p("One.") + "Stray words." + p("Two."), "Omitted text")
        self.assertIn("Stray words.", [f.actual for f in r.findings if f.kind == "Omitted text"][0])

    def test_unrecognised_element_with_text(self):
        r = self.assertError('<text:p>Known <loext:mystery>hidden words</loext:mystery> text.</text:p>', "Omitted text")
        self.assertIn(NOT_CHECKED, self.kinds_of(r, NOTE))
        self.assertTrue(any("loext:mystery in a paragraph, contains text" in f.message for f in r.findings))

    def test_ruby_text_is_reported_as_omitted(self):
        self.assertError('<text:p><text:ruby><text:ruby-base>Kanji</text:ruby-base><text:ruby-text>kana'
                         '</text:ruby-text></text:ruby></text:p>', "Omitted text")

    def test_dtd_is_refused(self):
        content = content_xml(p("x")).replace("<office:document-content",
                                              '<!DOCTYPE x [<!ENTITY e "boom">]><office:document-content', 1)
        r = self.read("", content=content)
        self.assertIsNone(r.paragraphs)
        self.assertIn("Unreadable input", self.kinds_of(r, ERROR))

    def test_package_problems(self):
        cases = {
            "no mimetype": dict(mimetype=None),
            "spreadsheet": dict(mimetype="application/vnd.oasis.opendocument.spreadsheet"),
            "master document": dict(mimetype="application/vnd.oasis.opendocument.text-master"),
            "template": dict(mimetype="application/vnd.oasis.opendocument.text-template"),
            "no manifest": dict(manifest="<x/>"),
            "encrypted": dict(manifest_entries='<manifest:file-entry manifest:full-path="content.xml">'
                                               '<manifest:encryption-data/></manifest:file-entry>'),
            "no text body": dict(content=content_xml("", body_wrapper="<office:spreadsheet/>")),
            "global text": dict(content=content_xml(p("x"), text_attrs=' text:global="true"')),
        }
        for label, kw in cases.items():
            with self.subTest(label):
                r = self.read(p("Text."), **kw)
                self.assertIsNone(r.paragraphs)
                self.assertTrue(set(self.kinds_of(r, ERROR)) & {"Unreadable input", "Linked subdocument"},
                                [f.message for f in r.findings])
        r = self.read(p("Text."), manifest_entries='<manifest:file-entry manifest:full-path="content.xml">'
                                                   '<manifest:encryption-data/></manifest:file-entry>')
        self.assertIn("password-protected", r.findings[0].message)

    def test_not_a_zip(self):
        path = self.write_text("book.odt", "plain text renamed")
        r = read_document(path, "book.odt")
        self.assertIsNone(r.paragraphs)


class OdtNotChecked(OdtBase):
    def assertLimited(self, body, words, **kw):
        r = self.read(body, **kw)
        self.assertEqual(self.kinds_of(r, ERROR), [], [f.message for f in r.findings])
        messages = " ".join(f.message for f in r.findings if f.kind == NOT_CHECKED)
        self.assertIn(words, messages)
        return r

    def test_picture(self):
        self.assertLimited('<text:p><draw:frame draw:name="Pic"><draw:image xlink:href="Pictures/a.png"/>'
                           '<svg:title>Alt text</svg:title></draw:frame>Caption.</text:p>', "picture(s)")

    def test_comment(self):
        r = self.assertLimited('<text:p>Commented<office:annotation><dc:creator>Ed</dc:creator><text:p>Remark'
                               '</text:p></office:annotation> text.</text:p>', "comment(s)")
        self.assertEqual(r.paragraphs[0].text, "Commented text.")

    def test_header_with_text_but_not_page_numbers_alone(self):
        def master(content):
            return ('<style:master-page style:name="Standard"><style:header>' + content
                    + "</style:header></style:master-page>")
        self.assertLimited(p("Body."), "header/footer", styles=styles_xml(master=master(p("Running head"))))
        r = self.read(p("Body."), styles=styles_xml(master=master(
            '<text:p><text:page-number text:select-page="current">1</text:page-number></text:p>')))
        self.assertEqual(r.findings, [])

    def test_symbol_font(self):
        fonts = '<style:font-face style:name="Wingdings" svg:font-family="Wingdings"/>'
        style = ('<style:style style:name="Sym" style:family="text"><style:text-properties '
                 'style:font-name="Wingdings"/></style:style>')
        self.assertLimited('<text:p>A <text:span text:style-name="Sym">J</text:span></text:p>', "symbol font",
                           styles=styles_xml(style, fonts=fonts))

    def test_unrecognised_element_without_text(self):
        self.assertLimited('<text:p>Text.<loext:marker/></text:p>', "does not recognise")


class OdtInWholeCheck(OdtBase):
    def test_hidden_text_in_manuscript_cannot_pass(self):
        manifest = self.make_book()
        body = with_body('<text:p>Extra <text:span text:style-name="Hide">hidden</text:span></text:p>')
        result = run_check(manifest, self.odt(body, automatic_styles=HIDE_TEXT))
        self.assertIncomplete(result, "Hidden text")

    def test_picture_gives_limited_coverage(self):
        manifest = self.make_book()
        body = with_body('<text:p><draw:frame><draw:image xlink:href="Pictures/a.png"/></draw:frame></text:p>')
        result = run_check(manifest, self.odt(body))
        self.assertEqual(result.status, "PASS (LIMITED COVERAGE)", [f.message for f in result.findings])
        self.assertEqual(result.exit_code, 0)


class OdtSafetyLimits(OdtBase):
    """The same limits as Word files: no DTDs, bounded depth, size and compression."""

    def test_dtd_is_refused(self):
        content = content_xml(p("Text."))
        content = content.replace("<office:document-content",
                                  '<!DOCTYPE x [<!ENTITY a "aaaa">]><office:document-content', 1)
        r = self.read("", content=content)
        self.assertEqual([(f.severity, f.kind) for f in r.findings], [(ERROR, "Unreadable input")])
        self.assertIn("DTD", r.findings[0].message)
        self.assertIsNone(r.paragraphs)

    def test_deep_nesting_is_refused(self):
        r = self.read("<text:p>" + "<text:span>" * 5000 + "x" + "</text:span>" * 5000 + "</text:p>")
        self.assertEqual([(f.severity, f.kind) for f in r.findings], [(ERROR, "Unreadable input")])

    def test_compression_bomb_is_refused(self):
        r = self.read(p("Text.") + "<text:p>" + " " * 20_000_000 + "</text:p>")
        self.assertEqual([(f.severity, f.kind) for f in r.findings], [(ERROR, "Unreadable input")])
        self.assertIn("safety limit", r.findings[0].message)
