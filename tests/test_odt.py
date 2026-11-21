"""OpenDocument text (.odt) files (1.8.0): as manuscript and as approved chapter files."""

from xml.sax.saxutils import escape

from publishing_checker.check import run_check
from publishing_checker.readers import NOT_CHECKED

from .docx_builder import make_docx_with_notes, note_ref
from .helpers import CHAPTERS, BookTestCase, book_lines, tree_snapshot
from .odt_builder import OUTLINE, book_odt, footnote, h, make_odt, p

FIRST = CHAPTERS[0][1][0]   # "Anna opened the shutters and looked at the grey water."
LAST = CHAPTERS[2][1][-1]   # "Then she slept."


def body_with(replace: dict | None = None, after: list | None = None) -> list:
    """The book as .odt body XML; replace maps a paragraph's text to raw XML."""
    out = []
    for heading, body in CHAPTERS:
        out.append(h(heading))
        out += [(replace or {}).get(t, p(t)) for t in body]
    return out + (after or [])


class OdtCompared(BookTestCase):
    def test_matching_odt_manuscript_passes_against_txt_and_docx_sources(self):
        for fmt in ("txt", "docx"):
            with self.subTest(fmt):
                manifest = self.make_book(fmt=fmt)
                path = self.path(f"book-{fmt}.odt")
                book_odt(path, CHAPTERS)
                self.assertPass(run_check(manifest, path))

    def test_odt_chapter_files_as_approved_sources(self):
        entries = []
        for n, (heading, body) in enumerate(CHAPTERS, start=1):
            make_odt(self.path(f"ch{n}.odt"), list(body))
            entries.append({"heading": heading, "source": f"ch{n}.odt", "protected": False})
        manifest = self.write_manifest({"manifest_version": 1, "title": "T", "sources_include_heading": False,
                                    "chapters": entries})
        self.assertPass(self.check_txt(book_lines(), manifest))

    def test_changed_word_is_a_difference(self):
        manifest = self.make_book()
        path = self.path("book.odt")
        make_odt(path, body_with({FIRST: p(FIRST.replace("grey", "blue"))}))
        result = run_check(manifest, path)
        self.assertDifferences(result, "Changed passage")

    def test_inline_markup_spaces_links_and_page_breaks(self):
        manifest = self.make_book()
        markup = ('<text:p text:style-name="Standard"><text:bookmark text:name="b"/>Anna '
                  '<text:span text:style-name="T1">opened</text:span> the<text:s/>shutters<text:tab/>and'
                  '<text:line-break/>looked at the <text:a xlink:href="#x"><office:event-listeners/>grey</text:a> '
                  '<loext:content-control>wa<text:soft-page-break/>ter.</loext:content-control></text:p>')
        path = self.path("book.odt")
        make_odt(path, body_with({FIRST: markup}))
        self.assertPass(run_check(manifest, path))

    def test_inputs_are_only_read(self):
        manifest = self.make_book()
        book_odt(self.path("book.odt"), CHAPTERS)
        before = tree_snapshot(self.dir)
        run_check(manifest, self.path("book.odt"))
        self.assertEqual(before, tree_snapshot(self.dir))


class OdtNotes(BookTestCase):
    """Footnotes are compared like Word's native notes, across the two formats."""

    def notes_book(self) -> str:
        entries = []
        for n, (heading, body) in enumerate(CHAPTERS, start=1):
            blocks = list(body)
            notes = None
            if n == 1:
                blocks[0] = f'<w:p><w:r><w:t>{escape(FIRST)}</w:t></w:r>{note_ref(1)}</w:p>'
                notes = {1: ["Grey as slate."]}
            make_docx_with_notes(self.path(f"ch{n}.docx"), blocks, footnotes=notes)
            entries.append({"heading": heading, "source": f"ch{n}.docx", "protected": False})
        return self.write_manifest({"manifest_version": 1, "title": "T", "sources_include_heading": False,
                                    "chapters": entries})

    def test_odt_footnote_matches_word_footnote(self):
        manifest = self.notes_book()
        path = self.path("book.odt")
        make_odt(path, body_with({FIRST: f'<text:p>{escape(FIRST)}{footnote("Grey as slate.")}</text:p>'}))
        self.assertPass(run_check(manifest, path))

    def test_changed_or_missing_note_is_a_difference(self):
        manifest = self.notes_book()
        changed = self.path("changed.odt")
        make_odt(changed, body_with({FIRST: f'<text:p>{escape(FIRST)}{footnote("Grey as stone.")}</text:p>'}))
        self.assertDifferences(run_check(manifest, changed))
        missing = self.path("missing.odt")
        book_odt(missing, CHAPTERS)
        self.assertDifferences(run_check(manifest, missing))

    def test_endnote_is_not_a_footnote(self):
        manifest = self.notes_book()
        path = self.path("book.odt")
        make_odt(path, body_with({FIRST: f'<text:p>{escape(FIRST)}{footnote("Grey as slate.", "endnote")}</text:p>'}))
        self.assertDifferences(run_check(manifest, path))


HIDE_P = ('<style:style style:name="P9" style:family="paragraph" style:parent-style-name="Standard">'
          '<style:text-properties text:display="none"/></style:style>')
HIDE_T = ('<style:style style:name="Hide" style:family="text"><style:text-properties text:display="none"/>'
          '</style:style><style:style style:name="Hide2" style:family="text" style:parent-style-name="Hide"/>')
SHOW_T = ('<style:style style:name="Show" style:family="text" style:parent-style-name="Hide">'
          '<style:text-properties text:display="true"/></style:style>')

# (name, extra body XML, keyword arguments for make_odt, expected ERROR kind)
CANNOT_PASS = [
    ("tracked changes", '<text:tracked-changes><text:changed-region text:id="c1"><text:deletion>'
     '<office:change-info><dc:creator>A</dc:creator></office:change-info><text:p>Gone words</text:p>'
     '</text:deletion></text:changed-region></text:tracked-changes>', {}, "Tracked changes"),
    ("change mark", '<text:p>More words<text:change text:change-id="c1"/></text:p>', {}, "Tracked changes"),
    ("hidden paragraph style", '<text:p text:style-name="P9">Secret words</text:p>',
     {"auto_styles": HIDE_P}, "Hidden text"),
    ("inherited hidden character style",
     '<text:p>Seen <text:span text:style-name="Hide2">secret</text:span></text:p>', {"styles": HIDE_T},
     "Hidden text"),
    ("hidden section", '<text:section text:name="S" text:display="none"><text:p>Secret words</text:p>'
     '</text:section>', {}, "Hidden text"),
    ("hidden text field", '<text:p>Seen<text:hidden-text text:condition="ooow:1" text:string-value="Secret" '
     'text:is-hidden="true"/></text:p>', {}, "Hidden text"),
    ("hidden paragraph field", '<text:p><text:hidden-paragraph text:condition="ooow:1"/>Maybe seen</text:p>',
     {}, "Hidden text"),
    ("conditional text", '<text:p><text:conditional-text text:condition="ooow:1" '
     'text:string-value-if-true="Yes" text:string-value-if-false="No">No</text:conditional-text></text:p>',
     {}, "Hidden text"),
    ("covered table cell", '<table:table table:name="T"><table:table-column/><table:table-row>'
     '<table:table-cell table:number-columns-spanned="2"><text:p>Cell</text:p></table:table-cell>'
     '<table:covered-table-cell><text:p>Merged away</text:p></table:covered-table-cell>'
     '</table:table-row></table:table>', {}, "Hidden text"),
    ("text box", '<text:p><draw:frame draw:name="F"><draw:text-box><text:p>Caption words</text:p>'
     '</draw:text-box></draw:frame>Seen</text:p>', {}, "Unsupported content"),
    ("repeated row", '<table:table table:name="T"><table:table-column/>'
     '<table:table-row table:number-rows-repeated="3"><table:table-cell><text:p>Again</text:p>'
     '</table:table-cell></table:table-row></table:table>', {}, "Unsupported content"),
    ("bullet list", '<text:list><text:list-item><text:p>An item</text:p></text:list-item></text:list>', {},
     "Automatic numbering"),
    ("linked section", '<text:section text:name="L"><text:section-source xlink:href="other.odt"/>'
     '<text:p>Copied words</text:p></text:section>', {}, "Linked content"),
    ("unknown inline element", '<text:p>A <text:frobnicate>secret words</text:frobnicate> b</text:p>', {},
     "Omitted text"),
    ("unknown block element", '<x:thing xmlns:x="urn:example"><text:p>Hidden away</text:p></x:thing>', {},
     "Omitted text"),
    ("text inside a marker", '<text:p>Seen<text:bookmark text:name="b">sneaky</text:bookmark></text:p>', {},
     "Omitted text"),
    ("unknown element inside a note", '<text:p>Seen<text:note text:note-class="footnote"><text:note-citation>1'
     '</text:note-citation><text:note-body><text:p>Note <text:frobnicate>secret</text:frobnicate></text:p>'
     '</text:note-body></text:note></text:p>', {}, "Omitted text"),
    ("numbering from a paragraph style", '<text:p text:style-name="Listed">An item</text:p>',
     {"styles": '<style:style style:name="Base" style:family="paragraph" style:list-style-name="L1"/>'
                '<style:style style:name="Listed" style:family="paragraph" style:parent-style-name="Base"/>'},
     "Automatic numbering"),
    ("numbering from the default paragraph style", "Seen",
     {"styles": '<style:default-style style:family="paragraph" style:list-style-name="L1"/>'},
     "Automatic numbering"),
    ("condition switching to a hidden style", '<text:p text:style-name="Standard" text:cond-style-name="C">'
     'Ghost words</text:p>',
     {"styles": '<style:style style:name="Gone" style:family="paragraph"><style:text-properties '
                'text:display="none"/></style:style><style:style style:name="C" style:family="paragraph">'
                '<style:map style:condition="table-header()" style:apply-style-name="Gone"/></style:style>'},
     "Hidden text"),
    ("field with no stored text", '<text:p>See chapter <text:chapter text:display="name" '
     'text:outline-level="1"/>.</text:p>', {}, "Unsupported content"),
    ("formula", '<text:p><draw:frame draw:name="F"><draw:object xlink:href="./Object 1"/></draw:frame></text:p>',
     {"manifest_extra": '<manifest:file-entry manifest:full-path="Object 1/" '
                        'manifest:media-type="application/vnd.oasis.opendocument.formula"/>'},
     "Unsupported content"),
    ("note inside a note", '<text:p>Seen<text:note text:note-class="footnote"><text:note-citation>1'
     '</text:note-citation><text:note-body><text:p>Outer' + footnote("Inner", n=2) +
     '</text:p></text:note-body></text:note></text:p>', {}, "Native footnotes/endnotes"),
]


class OdtCannotPass(BookTestCase):
    def test_content_that_cannot_be_read_as_shown_is_an_error(self):
        manifest = self.make_book()
        for name, xml, kw, kind in CANNOT_PASS:
            with self.subTest(name):
                path = self.path(name.replace(" ", "_") + ".odt")
                make_odt(path, body_with(after=[xml]), **kw)
                self.assertIncomplete(run_check(manifest, path), kind)

    def test_a_style_that_shows_text_again_is_respected(self):
        manifest = self.make_book()
        path = self.path("book.odt")
        make_odt(path, body_with({LAST: '<text:p><text:span text:style-name="Show">Then she slept.</text:span>'
                                        '</text:p>'}), styles=HIDE_T + SHOW_T)
        self.assertPass(run_check(manifest, path))

    def test_numbered_headings_are_an_error_unnumbered_are_not(self):
        manifest = self.make_book()
        numbered = self.path("numbered.odt")
        book_odt(numbered, CHAPTERS, outline=OUTLINE.replace('text:level="1" style:num-format=""',
                                                             'text:level="1" style:num-format="1"'))
        self.assertIncomplete(run_check(manifest, numbered), "Automatic numbering")
        plain = self.path("plain.odt")
        book_odt(plain, CHAPTERS)
        self.assertPass(run_check(manifest, plain))

    def test_damaged_or_unsuitable_packages(self):
        manifest = self.make_book()
        cases = {
            "not a zip": None,
            "spreadsheet": {"mimetype": "application/vnd.oasis.opendocument.spreadsheet"},
            "master document": {"mimetype": "application/vnd.oasis.opendocument.text-master"},
            "global text": {"text_attrs": ' text:global="true"'},
            "password": {"manifest_extra": '<manifest:file-entry manifest:full-path="x"><manifest:encryption-data'
                                           ' manifest:checksum="x"/></manifest:file-entry>'},
            "no content": {"extra": {"content.xml": None}},
            "no mimetype": {"extra": {"mimetype": None}},
        }
        for name, kw in cases.items():
            with self.subTest(name):
                path = self.path(name.replace(" ", "_") + ".odt")
                if kw is None:
                    self.write_text(path, "\n\n".join(book_lines()))
                else:
                    book_odt(path, CHAPTERS, **kw)
                self.assertIncomplete(run_check(manifest, path), "Unreadable input")

    def test_dtd_in_content_is_refused(self):
        manifest = self.make_book()
        path = self.path("dtd.odt")
        book_odt(path, CHAPTERS)
        make_odt(path, [], extra={"content.xml": '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e "boom">]><x>&e;</x>'})
        self.assertEqual(run_check(manifest, path).status, "ERROR")


class OdtLimitedCoverage(BookTestCase):
    def coverage(self, **kw):
        manifest = self.make_book()
        path = self.path("book.odt")
        make_odt(path, **kw)
        result = run_check(manifest, path)
        return result, [f.message for f in result.findings if f.kind == NOT_CHECKED]

    def test_pictures_comments_and_typed_headers_are_named(self):
        picture = '<text:p><draw:frame draw:name="P"><draw:image xlink:href="Pictures/a.png"/></draw:frame></text:p>'
        comment = f'<text:p>{escape(LAST)}<office:annotation><dc:creator>X</dc:creator><text:p>A remark</text:p>' \
                  '</office:annotation></text:p>'
        header = ('<style:master-page style:name="Standard"><style:header><text:p>Running head</text:p>'
                  '</style:header></style:master-page>')
        for name, kw, words in (("picture", {"body": body_with(after=[picture])}, "picture"),
                                ("comment", {"body": body_with({LAST: comment})}, "comment"),
                                ("header", {"body": body_with(), "master": header}, "Running head"),
                                ("title field in a header", {"body": body_with(), "master": header.replace(
                                    "Running head", "<text:title/>")}, "header/footer")):
            with self.subTest(name):
                result, notes = self.coverage(**kw)
                self.assertEqual(result.status, "PASS (LIMITED COVERAGE)", notes)
                self.assertTrue(any(words in m for m in notes), notes)

    def test_page_number_footer_is_not_reported(self):
        footer = ('<style:master-page style:name="Standard"><style:footer><text:p><text:page-number '
                  'text:select-page="current">7</text:page-number></text:p></style:footer></style:master-page>')
        result, notes = self.coverage(body=body_with(), master=footer)
        self.assertPass(result)
        self.assertEqual(notes, [])
