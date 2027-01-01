"""Independent, synthetic author-facing checks against cece965."""

from publishing_checker.check import PASS, run_check

from .docx_builder import make_docx_with_notes, note_ref, para
from .epub_builder import make_epub, xhtml
from .helpers import BookTestCase


class PublishingAttack(BookTestCase):
    def approved(self, **settings):
        return self.make_book([("North", ["The gate was shut."])],
                              protected=(1,), extra=settings)

    def epub(self, body, head="", extras=(), **settings):
        path = self.path("book.epub")
        page = xhtml("<h1>North</h1>" + body, head=head)
        make_epub(path, [("north.xhtml", page), *extras])
        return run_check(self.approved(**settings), path)

    def test_note_changes_sentence(self):
        manifest = self.make_book([("North", ["Placeholder"])], fmt="docx")
        body = (f"<w:p><w:r><w:t>Rain fell.</w:t></w:r>{note_ref(1)}"
                f"<w:r><w:t>Snow fell.</w:t></w:r>{note_ref(2)}</w:p>")
        # Both marks stay put. Only the first claim had supporting evidence.
        make_docx_with_notes(self.path("sources/ch1.docx"), [body],
                             footnotes={1: ["Rain gauge log."], 2: [""]})
        book = self.path("book.docx")
        make_docx_with_notes(book, ["North", body],
                             footnotes={1: [""], 2: ["Rain gauge log."]})
        self.assertFalse(run_check(manifest, book).passed)

    def test_hidden_word_row(self):
        row = ("<w:tbl><w:tr><w:trPr><w:hidden/></w:trPr><w:tc>"
               + para("The gate was shut.") + "</w:tc></w:tr></w:tbl>")
        book = self.write_docx("book.docx", ["North", row])
        self.assertIncomplete(run_check(self.approved(), book))

    def test_word_text_outside_field(self):
        # Without a surrounding complex field, instrText is ordinary run text.
        extra = "<w:p><w:r><w:instrText>The key was inside.</w:instrText></w:r></w:p>"
        book = self.write_docx("book.docx", ["North", "The gate was shut.", extra])
        self.assertFalse(run_check(self.approved(), book).passed)

    def test_unreadable_spine_page(self):
        # A missing </style> swallows the entire second document.
        broken = xhtml("<h1>South</h1><p>We fled.</p>", head="<style>p{color:red}")
        result = self.epub("<p>The gate was shut.</p>", extras=[("south.xhtml", broken)])
        self.assertNotEqual(result.status, PASS)

    def test_hidden_inline_chapter(self):
        result = self.epub('<p style="display:/**/none">The gate was shut.</p>')
        self.assertIncomplete(result, "Hidden text")

    def test_generated_sentence(self):
        result = self.epub('<p data-end=" It was not locked.">The gate was shut.</p>',
                           head="<style>p::after { content: attr(data-end) }</style>")
        self.assertNotEqual(result.status, PASS)

    def test_excluded_chapter_reflowed(self):
        manifest = self.make_book([("North", ["Rain fell.", "We ran."])],
                                  extra={"epub_leave_out": ["cover.xhtml"]})
        book = self.path("book.epub")
        make_epub(book, [("cover.xhtml", xhtml("<p>Rain fell. We ran.</p>")),
                         ("north.xhtml", xhtml("<h1>North</h1><p>Rain fell.</p><p>We ran.</p>"))])
        self.assertIncomplete(run_check(manifest, book), "Manifest problem")

    def test_visible_css_comment(self):
        self.assertPass(self.epub('<p style="/* display:none */ color:black">The gate was shut.</p>'))

    def test_numeric_note_id(self):
        manifest = self.make_book([("North", ["Placeholder"])], fmt="docx")
        body = "<w:p><w:r><w:t>Rain fell.</w:t></w:r>" + note_ref(1) + "</w:p>"
        notes = {1: ["Weather log."]}
        make_docx_with_notes(self.path("sources/ch1.docx"), [body], footnotes=notes)
        book = self.path("book.docx")
        # Decimal 01 refers to the same note as decimal 1.
        make_docx_with_notes(book, ["North", body.replace('w:id="1"', 'w:id="01"')],
                             footnotes=notes)
        self.assertPass(run_check(manifest, book))
