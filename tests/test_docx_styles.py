"""Style inheritance and styles-part loading: hidden text or automatic
numbering that comes from defaults or inherited styles must never PASS."""

from publishing_checker.check import run_check

from .docx_builder import W_NS, make_docx, para
from .helpers import CHAPTERS, BookTestCase, book_lines

HEAD = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:styles xmlns:w="{W_NS}">'

# Close to what Word itself writes: fonts/spacing defaults, a default paragraph,
# character, table and numbering style, a heading, and a list (numbering-type)
# style that is not applied to any paragraph.
ORDINARY_STYLES = HEAD + (
    '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri"/><w:sz w:val="22"/></w:rPr>'
    '</w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="160"/></w:pPr></w:pPrDefault></w:docDefaults>'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
    '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
    '<w:rPr><w:b/><w:sz w:val="32"/></w:rPr></w:style>'
    '<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont">'
    '<w:name w:val="Default Paragraph Font"/></w:style>'
    '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/>'
    '<w:tblPr><w:tblInd w:w="0" w:type="dxa"/></w:tblPr></w:style>'
    '<w:style w:type="numbering" w:default="1" w:styleId="NoList"><w:name w:val="No List"/></w:style>'
    '<w:style w:type="numbering" w:styleId="MyBullets"><w:name w:val="My Bullets"/>'
    '<w:pPr><w:numPr><w:numId w:val="7"/></w:numPr></w:pPr></w:style>'
    '</w:styles>')

HIDDEN_DEFAULT_PARAGRAPH = HEAD + (
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    '<w:rPr><w:vanish/></w:rPr></w:style></w:styles>')

HIDDEN_DOC_DEFAULTS = HEAD + (
    '<w:docDefaults><w:rPrDefault><w:rPr><w:vanish/></w:rPr></w:rPrDefault></w:docDefaults>'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
    '</w:styles>')

NUMBERED_DEFAULT_PARAGRAPH = HEAD + (
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    '<w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr></w:style></w:styles>')

NUMBERED_DOC_DEFAULTS = HEAD + (
    '<w:docDefaults><w:pPrDefault><w:pPr><w:numPr><w:numId w:val="3"/></w:numPr></w:pPr></w:pPrDefault>'
    '</w:docDefaults></w:styles>')

HIDDEN_DEFAULT_CHARACTER = HEAD + (
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
    '<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont">'
    '<w:rPr><w:vanish/></w:rPr></w:style></w:styles>')

# Child turns numbering off (numId 0) but inherits vanish from its parent.
# Regression: the old traversal stopped at the numPr and missed the parent.
NUMPR_THEN_HIDDEN_PARENT = HEAD + (
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
    '<w:style w:type="paragraph" w:styleId="Parent"><w:basedOn w:val="Normal"/><w:rPr><w:vanish/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Child"><w:basedOn w:val="Parent"/>'
    '<w:pPr><w:numPr><w:numId w:val="0"/></w:numPr></w:pPr></w:style></w:styles>')

GRANDPARENT_NUMBERED = HEAD + (
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    '<w:pPr><w:numPr><w:numId w:val="2"/></w:numPr></w:pPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Body"><w:basedOn w:val="Normal"/></w:style>'
    '<w:style w:type="paragraph" w:styleId="Body2"><w:basedOn w:val="Body"/></w:style></w:styles>')

LOOPING_STYLES = HEAD + (
    '<w:style w:type="paragraph" w:default="1" w:styleId="A"><w:basedOn w:val="B"/></w:style>'
    '<w:style w:type="paragraph" w:styleId="B"><w:basedOn w:val="A"/><w:rPr><w:vanish/></w:rPr></w:style>'
    '</w:styles>')

HIDDEN_TABLE_STYLE = HEAD + (
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
    '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:tblStylePr w:type="firstRow">'
    '<w:rPr><w:vanish/></w:rPr></w:tblStylePr></w:style></w:styles>')

TABLE = ("<w:tbl><w:tblPr/><w:tr><w:tc><w:p><w:r><w:t>Tide</w:t></w:r></w:p></w:tc></w:tr>"
         "<w:tr><w:tc><w:p><w:r><w:t>Noon</w:t></w:r></w:p></w:tc></w:tr></w:tbl>")

STYLES_REL = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
              '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
              '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
              'relationships/styles" Target="{target}"{mode}/></Relationships>')


class StyleInheritance(BookTestCase):
    def check(self, styles, blocks=None, **kw):
        manifest = self.make_book()
        path = self.path("book.docx")
        make_docx(path, blocks or book_lines(), styles, **kw)   # no pStyle / rStyle anywhere
        return run_check(manifest, path)

    def test_ordinary_document_still_passes(self):
        self.assertPass(self.check(ORDINARY_STYLES))

    def test_ordinary_document_with_heading_style_and_table_passes(self):
        chapters = [(CHAPTERS[0][0], ["Tide", "Noon"])] + CHAPTERS[1:]
        manifest = self.make_book(chapters)
        lines = book_lines(chapters)
        headings = {h for h, _ in chapters}
        blocks = [para(t, "Heading1") if t in headings else t for t in lines]
        blocks[1:3] = [TABLE]
        path = self.path("book.docx")
        make_docx(path, blocks, ORDINARY_STYLES)
        self.assertPass(run_check(manifest, path))

    def test_hidden_default_paragraph_style(self):
        self.assertIncomplete(self.check(HIDDEN_DEFAULT_PARAGRAPH), "Hidden text")

    def test_hidden_document_defaults(self):
        self.assertIncomplete(self.check(HIDDEN_DOC_DEFAULTS), "Hidden text")

    def test_numbered_default_paragraph_style(self):
        self.assertIncomplete(self.check(NUMBERED_DEFAULT_PARAGRAPH), "Automatic numbering")

    def test_numbered_document_defaults(self):
        self.assertIncomplete(self.check(NUMBERED_DOC_DEFAULTS), "Automatic numbering")

    def test_hidden_default_character_style(self):
        self.assertIncomplete(self.check(HIDDEN_DEFAULT_CHARACTER), "Hidden text")

    def test_unknown_paragraph_style_falls_back_to_default(self):
        blocks = [para(t, "NoSuchStyle") for t in book_lines()]
        self.assertIncomplete(self.check(HIDDEN_DEFAULT_PARAGRAPH, blocks), "Hidden text")

    def test_hidden_ancestor_found_past_numbering_override(self):
        blocks = book_lines()
        blocks[1] = para(blocks[1], "Child")
        result = self.check(NUMPR_THEN_HIDDEN_PARENT, blocks)
        self.assertIncomplete(result, "Hidden text")
        self.assertNotIn("Automatic numbering", self.kinds(result))  # numId 0 = numbering off

    def test_numbering_inherited_from_grandparent(self):
        blocks = book_lines()
        blocks[1] = para(blocks[1], "Body2")
        self.assertIncomplete(self.check(GRANDPARENT_NUMBERED, blocks), "Automatic numbering")

    def test_direct_numbering_off_overrides_numbered_default(self):
        off = '<w:pPr><w:numPr><w:numId w:val="0"/></w:numPr></w:pPr>'
        blocks = [para(t).replace("<w:p>", "<w:p>" + off, 1) for t in book_lines()]
        self.assertPass(self.check(NUMBERED_DEFAULT_PARAGRAPH, blocks))

    def test_direct_visible_run_overrides_hidden_default(self):
        blocks = [para(t).replace("<w:r>", '<w:r><w:rPr><w:vanish w:val="0"/></w:rPr>')
                  for t in book_lines()]
        self.assertPass(self.check(HIDDEN_DOC_DEFAULTS, blocks))

    def test_basedon_loop_is_safe_and_conservative(self):
        self.assertIncomplete(self.check(LOOPING_STYLES), "Hidden text")

    def test_hidden_table_style(self):
        blocks = book_lines()
        blocks.insert(1, TABLE)
        self.assertIncomplete(self.check(HIDDEN_TABLE_STYLE, blocks), "Hidden text")

    def test_empty_numbered_paragraph_is_flagged(self):
        # An empty numbered paragraph still displays a generated number.
        blocks = book_lines()
        blocks.insert(1, '<w:p><w:pPr><w:numPr><w:numId w:val="5"/></w:numPr></w:pPr></w:p>')
        self.assertIncomplete(self.check(ORDINARY_STYLES, blocks), "Automatic numbering")


class StylesPartLoading(BookTestCase):
    def check(self, **kw):
        manifest = self.make_book()
        path = self.path("book.docx")
        make_docx(path, book_lines(), **kw)
        return run_check(manifest, path)

    def test_styles_part_followed_through_relationships(self):
        # A harmless word/styles.xml exists, but the document uses another part.
        result = self.check(styles_xml=ORDINARY_STYLES,
                            doc_rels=STYLES_REL.format(target="custom/house.xml", mode=""),
                            extra_parts={"word/custom/house.xml": HIDDEN_DEFAULT_PARAGRAPH})
        self.assertIncomplete(result, "Hidden text")

    def test_absolute_styles_target(self):
        result = self.check(styles_xml=None,
                            doc_rels=STYLES_REL.format(target="/word/custom/house.xml", mode=""),
                            extra_parts={"word/custom/house.xml": NUMBERED_DEFAULT_PARAGRAPH})
        self.assertIncomplete(result, "Automatic numbering")

    def test_referenced_styles_part_missing(self):
        self.assertIncomplete(self.check(styles_xml=None), "Unreadable styles")

    def test_styles_part_malformed(self):
        self.assertIncomplete(self.check(styles_xml=HEAD + "<w:style>"), "Unreadable styles")

    def test_external_styles_part(self):
        result = self.check(doc_rels=STYLES_REL.format(target="http://example.invalid/s.xml",
                                                       mode=' TargetMode="External"'))
        self.assertIncomplete(result, "Unreadable styles")

    def test_malformed_document_relationships(self):
        self.assertIncomplete(self.check(doc_rels="<Relationships"), "Unreadable styles")

    def test_no_relationships_and_no_styles_passes(self):
        self.assertPass(self.check(styles_xml=None, doc_rels=None))

    def test_unreferenced_styles_part_is_not_ignored(self):
        # Word might repair such a package and apply the styles, so don't guess.
        self.assertIncomplete(self.check(styles_xml=HIDDEN_DEFAULT_PARAGRAPH, doc_rels=None),
                              "Unreadable styles")
