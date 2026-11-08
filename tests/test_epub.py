"""EPUB manuscripts (1.7.0): the published book checked against the approved chapters."""

import zipfile

from publishing_checker.check import run_check
from publishing_checker.findings import NOTE
from publishing_checker.readers import NOT_CHECKED, read_document

from .epub_builder import book_epub, make_epub, paras, xhtml
from .helpers import CHAPTERS, BookTestCase, book_lines


def chapter_docs(chapters=CHAPTERS, change=None):
    """One XHTML document per chapter; change(n, body_html) may alter a chapter's markup."""
    docs = []
    for n, (heading, body) in enumerate(chapters, start=1):
        html = f"<h1>{heading}</h1>" + paras(body)
        docs.append((f"chapter{n:02}.xhtml", xhtml(change(n, html) if change else html)))
    return docs


class EpubCompared(BookTestCase):
    def test_matching_epub_passes_against_txt_and_docx_sources(self):
        for fmt in ("txt", "docx"):
            with self.subTest(fmt):
                manifest = self.make_book(fmt=fmt)
                path = self.path(f"book-{fmt}.epub")
                book_epub(path, CHAPTERS)
                self.assertPass(run_check(manifest, path))

    def test_changed_word_in_the_epub_is_a_difference(self):
        manifest = self.make_book()
        chapters = [CHAPTERS[0], (CHAPTERS[1][0], ["At noon a stranger knocked at the gate."] + CHAPTERS[1][1][1:]),
                    CHAPTERS[2]]
        path = self.path("book.epub")
        book_epub(path, chapters)
        result = run_check(manifest, path)
        self.assertDifferences(result, "Changed passage")
        self.assertTrue(any("chapter02.xhtml" in f.manuscript for f in result.findings))

    def test_missing_and_reordered_chapters(self):
        manifest = self.make_book()
        path = self.path("short.epub")
        book_epub(path, CHAPTERS[:2])
        self.assertDifferences(run_check(manifest, path), "Missing chapter")
        swapped = self.path("swapped.epub")
        book_epub(swapped, [CHAPTERS[1], CHAPTERS[0], CHAPTERS[2]])
        self.assertDifferences(run_check(manifest, swapped))

    def test_reading_order_follows_the_spine_not_file_names(self):
        manifest = self.make_book()
        docs = chapter_docs()
        path = self.path("book.epub")
        make_epub(path, [docs[0], docs[2], docs[1]])   # spine order: 1, 3, 2
        self.assertDifferences(run_check(manifest, path))

    def test_inline_markup_entities_and_line_breaks(self):
        chapters = [(CHAPTERS[0][0], ["Anna opened the shutters and looked at the grey water."])] + CHAPTERS[1:]
        manifest = self.make_book(chapters)
        markup = ('<p>Anna <em>opened</em> the <span class="x">shutters</span> and<br/>looked at the '
                  '<a href="#g">grey</a>&#160;water.</p>')
        docs = chapter_docs(chapters, lambda n, html: html if n > 1 else f"<h1>{CHAPTERS[0][0]}</h1>{markup}")
        path = self.path("book.epub")
        make_epub(path, docs)
        self.assertPass(run_check(manifest, path))

    def test_block_elements_end_paragraphs(self):
        path = self.path("b.epub")
        make_epub(path, [("a.xhtml", xhtml("<div>Before<p>Inside</p>After</div><blockquote>Quoted</blockquote>"
                                           "<table><tr><td>Cell one</td><td>Cell two</td></tr></table>"))])
        texts = [p.text for p in read_document(path, "b.epub").paragraphs]
        self.assertEqual(texts, ["Before", "Inside", "After", "Quoted", "Cell one", "Cell two"])

    def test_head_scripts_and_comments_are_not_text(self):
        path = self.path("b.epub")
        make_epub(path, [("a.xhtml", xhtml("<p>Text<!-- hidden note --></p><script>var x = 1;</script>",
                                           head="<style>p { margin: 0 }</style>"))])
        r = read_document(path, "b.epub")
        self.assertEqual([p.text for p in r.paragraphs], ["Text"])
        self.assertFalse([f for f in r.findings if f.kind == NOT_CHECKED])


class EpubNeverAFalsePass(BookTestCase):
    def check_epub(self, docs, manifest=None, **kw):
        manifest = manifest or self.make_book()
        path = self.path("book.epub")
        make_epub(path, docs, **kw)
        return run_check(manifest, path)

    def test_hidden_text_is_an_error(self):
        for markup in ('<span hidden="hidden">secret</span>', '<span style="display: none">secret</span>',
                       '<span style="visibility:hidden">secret</span>', '<span style="font-size:0">secret</span>'):
            with self.subTest(markup):
                docs = chapter_docs(change=lambda n, html: html + f"<p>{markup}</p>" if n == 1 else html)
                self.assertIncomplete(self.check_epub(docs), "Hidden text")

    def test_drm_is_an_error_but_font_obfuscation_is_not(self):
        enc = ('<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
               'xmlns:enc="http://www.w3.org/2001/04/xmlenc#"><enc:EncryptedData>'
               '<enc:EncryptionMethod Algorithm="{}"/></enc:EncryptedData></encryption>')
        drm = self.check_epub(chapter_docs(), extra={"META-INF/encryption.xml": enc.format(
            "http://www.w3.org/2001/04/xmlenc#aes128-cbc")})
        self.assertIncomplete(drm, "Unreadable input")
        self.assertTrue(any("DRM" in f.message for f in drm.findings))
        fonts = self.check_epub(chapter_docs(), extra={"META-INF/encryption.xml": enc.format(
            "http://www.idpf.org/2008/embedding")})
        self.assertPass(fonts)

    def test_not_an_epub(self):
        for name, kw in [("no mimetype", {"mimetype": None}), ("wrong mimetype", {"mimetype": "application/zip"}),
                         ("no container", {"container": None})]:
            with self.subTest(name):
                self.assertIncomplete(self.check_epub(chapter_docs(), **kw), "Unreadable input")
        path = self.path("plain.epub")
        with open(path, "wb") as fh:
            fh.write(b"this is not a zip file")
        self.assertIncomplete(run_check(self.make_book(), path), "Unreadable input")

    def test_spine_problems_are_errors(self):
        docs = chapter_docs()
        self.assertIncomplete(self.check_epub(docs, spine_extra='<itemref idref="missing"/>'),
                              "Unreadable input")
        self.assertIncomplete(self.check_epub(docs, spine_extra='<itemref idref="d0"/>'), "Unreadable input")
        escaped = self.check_epub([("../../evil.xhtml", xhtml("<p>x</p>"))])
        self.assertIncomplete(escaped, "Unreadable input")

    def test_equations_are_an_error(self):
        docs = chapter_docs(change=lambda n, html: html + '<p><math><mi>x</mi></math></p>' if n == 3 else html)
        self.assertIncomplete(self.check_epub(docs), "Unsupported content")

    def test_content_not_compared_limits_coverage(self):
        cases = {
            "picture": '<p><img src="a.png" alt="A lighthouse"/></p>',
            "svg text": '<svg xmlns="http://www.w3.org/2000/svg"><text>Label</text></svg>',
            "list": "<ul><li>One</li></ul>",
            "quotation element": "<p><q>Quoted</q></p>",
            "unknown element": "<p><blink>Odd</blink></p>",
        }
        for name, markup in cases.items():
            with self.subTest(name):
                docs = chapter_docs(change=lambda n, html: html + markup if n == 3 else html)
                result = self.check_epub(docs)
                self.assertNotEqual(result.status, "PASS")
                self.assertIn(NOT_CHECKED, self.kinds(result, NOTE))

    def test_style_sheets_that_can_hide_or_add_text_limit_coverage(self):
        for css in (".x { display: none }", "p::before { content: '* ' }"):
            with self.subTest(css):
                result = self.check_epub(chapter_docs(), css=css)
                self.assertEqual(result.status, "PASS (LIMITED COVERAGE)",
                                 [f.message for f in result.findings])
        self.assertPass(self.check_epub(chapter_docs(), css="p { text-indent: 1em; font-style: italic }"))
        inline = chapter_docs(change=lambda n, html: html)
        inline[0] = ("chapter01.xhtml", inline[0][1].replace("<head>", "<head><style>.a{display:none}</style>"))
        self.assertEqual(self.check_epub(inline).status, "PASS (LIMITED COVERAGE)")

    def test_documents_outside_the_reading_order_are_named(self):
        docs = chapter_docs() + [("notes.xhtml", xhtml("<p>Pop-up note text.</p>"))]
        result = self.check_epub(docs, linear={"notes.xhtml": "no"})
        self.assertEqual(result.status, "PASS (LIMITED COVERAGE)")
        self.assertTrue(any('linear="no"' in f.message for f in result.findings))

    def test_typed_note_markers_never_imitate_word_notes(self):
        # The text "[footnote]" in an EPUB is ordinary text, never a Word note.
        from .docx_builder import make_docx_with_notes, note_ref
        manifest = self.make_book(fmt="docx")
        body = list(CHAPTERS[0][1])
        body[1] = (f'<w:p><w:r><w:t>{body[1]}</w:t></w:r>{note_ref(1)}</w:p>')
        make_docx_with_notes(self.path("sources", "ch1.docx"), body, footnotes={1: ["A note."]})
        lines = list(CHAPTERS[0][1])
        lines[1] += "[footnote]"
        lines.insert(2, "[footnote text] A note.")
        path = self.path("book.epub")
        book_epub(path, [(CHAPTERS[0][0], lines)] + CHAPTERS[1:])
        self.assertDifferences(run_check(manifest, path))

    def test_note_references_are_explained(self):
        docs = chapter_docs(change=lambda n, html: html.replace(
            "The ferry was late again.",
            'The ferry was late again.<a epub:type="noteref" href="#n1">1</a>') if n == 1 else html)
        result = self.check_epub(docs)
        self.assertDifferences(result)
        self.assertTrue(any("note reference" in f.message for f in result.findings if f.severity == NOTE))

    def test_limits_apply(self):
        import unittest.mock as mock
        from publishing_checker import epub
        with mock.patch.object(epub, "MAX_XML_NODES", 5):
            self.assertIncomplete(self.check_epub(chapter_docs()), "Unreadable input")

    def test_utf16_and_bad_encoding(self):
        good = xhtml("<h1>Chapter 1: Morning</h1>" + paras(CHAPTERS[0][1]))
        path = self.path("u16.epub")
        make_epub(path, [("a.xhtml", good.encode("utf-16"))])
        r = read_document(path, "u16.epub")
        self.assertEqual([p.text for p in r.paragraphs], [CHAPTERS[0][0]] + CHAPTERS[0][1])
        latin = self.path("latin.epub")
        make_epub(latin, [("a.xhtml", good.replace("grey", "gr\u00e9y").encode("latin-1"))])
        r = read_document(latin, "latin.epub")
        self.assertIsNone(r.paragraphs)
        self.assertTrue(any("not valid UTF-8" in f.message for f in r.findings))
        bad = self.path("bad.epub")
        with zipfile.ZipFile(bad, "w") as zf:
            zf.writestr("mimetype", "application/epub+zip")
        self.assertIsNone(read_document(bad, "bad.epub").paragraphs)


class EpubAsAnyInput(BookTestCase):
    def test_book_lines_unchanged_helper(self):
        # The EPUB builder and the plain book agree on the text.
        path = self.path("b.epub")
        book_epub(path, CHAPTERS)
        self.assertEqual([p.text for p in read_document(path, "b").paragraphs], book_lines())
