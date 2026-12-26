"""The ten faults a full code check found on 2026-12-26 (1.9.2). Each test failed on 1.9.1."""

import time
import types
from unittest import mock

from publishing_checker import ai_review as ai
from publishing_checker import creditcore as cc
from publishing_checker import epub
from publishing_checker import manifest_builder as mb
from publishing_checker import report_view as rv
from publishing_checker.manifest_editor import ManifestEditor
from publishing_checker.readers import read_document

from . import test_gui_logic as gui_logic
from .docx_builder import DEFAULT_STYLES, DOC_RELS, ROOT_RELS, W_NS, make_docx
from .epub_builder import make_epub, xhtml
from .helpers import CHAPTERS, BookTestCase, book_lines

REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


class Window(BookTestCase):
    open_window = gui_logic.GuiLogic.open_window
    close_window = gui_logic.GuiLogic.close_window

    def editor(self, dirty):
        _m, _b, cmd = self.open_window()
        window = cmd["Run check"].__self__
        window.editor = mock.MagicMock(dirty=dirty)
        window.editor.alive.return_value = True
        return window, self.tk.Tk.return_value

    def test_closing_the_window_asks_about_an_unsaved_manifest(self):
        window, root = self.editor(dirty=True)
        window.messagebox.askyesno.return_value = False
        self.close_window()
        root.destroy.assert_not_called()
        self.assertFalse(window.closing)
        window.messagebox.askyesno.return_value = True
        self.close_window()
        root.destroy.assert_called_once()

    def test_a_saved_manifest_is_not_asked_about(self):
        window, root = self.editor(dirty=False)
        self.close_window()
        window.messagebox.askyesno.assert_not_called()
        root.destroy.assert_called_once()

    def test_suggest_headings_sees_a_manuscript_chosen_later(self):
        editor = object.__new__(ManifestEditor)
        editor.win, editor.manuscript = mock.MagicMock(), ""
        editor.app = types.SimpleNamespace(manuscript_var=gui_logic.FakeVar(), messagebox=mock.MagicMock())
        editor.draft = mb.Draft()
        editor.draft.chapters.append(mb.ChapterDraft(source=self.write_paragraphs("ch1.txt", CHAPTERS[0][1])))
        self.assertEqual(editor.apply_suggestions(quiet=True), 0)
        editor.app.manuscript_var.set(self.write_paragraphs("book.txt", book_lines()))
        self.assertEqual(editor.apply_suggestions(quiet=True), 1)
        self.assertEqual(editor.draft.chapters[0].heading, CHAPTERS[0][0])


class Results(BookTestCase):
    def test_a_paragraph_missing_in_the_middle_is_placed_before_the_next_one(self):
        lines = book_lines()
        lines.remove("The ferry was late again.")
        result = self.check_txt(lines)
        missing = next(f for f in result.findings if f.kind == "Missing passage")
        self.assertIn("expected just before", missing.manuscript)
        self.assertIn("paragraph 3", missing.manuscript)

    def test_paragraphs_missing_in_two_places_are_two_findings(self):
        lines = book_lines()
        for gone in "Anna opened the shutters and looked at the grey water.", "She made tea, as she always did.":
            lines.remove(gone)
        missing = [f for f in self.check_txt(lines).findings if f.kind == "Missing passage"]
        self.assertEqual(len({f.manuscript for f in missing}), 2, [f.manuscript for f in missing])

    def test_a_missing_paragraph_after_a_changed_one_is_placed_after_it(self):
        lines = book_lines()
        lines.remove("“I have come about the lighthouse,” he said.")
        lines[lines.index("At noon a stranger knocked at the door.")] = "At noon a stranger knocked on the door."
        result = self.check_txt(lines)
        missing = next(f for f in result.findings if f.kind == "Missing passage")
        after = next(f for f in result.findings if f.kind == "Changed passage")
        place = int(missing.manuscript.split("paragraph ")[-1].split()[0].strip(".,;"))
        self.assertGreater(place, int(after.manuscript.split("paragraph ")[-1].split()[0].strip(".,;")))

    def test_a_page_of_unclosed_comments_is_read_at_once(self):
        for words in ("<!--", "<![CDATA["):
            text = words * 200_000
            started = time.perf_counter()
            self.assertEqual(epub._plain_cdata(text), text)
            self.assertLess(time.perf_counter() - started, 5)
        self.assertEqual(epub._plain_cdata("a<!-- b --><![CDATA[c & d]]><!-- e<![CDATA[f]]>"), "a<!-- b -->c &amp; d<!-- ef")

    def test_a_try_that_may_have_been_charged_counts_when_the_last_error_was_free(self):
        down, busy = RuntimeError("server error"), RuntimeError("busy")
        down.status_code, busy.status_code = 500, 529
        client = mock.Mock()
        with mock.patch.object(cc.time, "sleep"):
            log = cc.UsageLog(self.path("usage.jsonl"))
            for turn in range(4):
                client.beta.messages.stream.side_effect = [down] + [busy] * cc.RETRIES
                with self.assertRaises((RuntimeError, cc.ClaudeCallError)) as caught:
                    cc.generate_json(client, settings=cc.CallSettings(), budget=cc.Budget(500, 1500, log), usage_log=log, program="p",
                                     label="x", system="s", user="u", schema={}, max_tokens=1000, keep=True)
        self.assertIn("tried 3 times", str(caught.exception))

    def test_cdata_text_in_an_epub_is_read(self):
        path = self.path("book.epub")
        make_epub(path, [("a.xhtml", xhtml("<p>Hello.</p><p><![CDATA[Extra <b> & more.]]></p>"
                                           "<!-- <![CDATA[A comment.]]> -->"))])
        self.assertEqual([p.text for p in read_document(path, "book.epub").paragraphs],
                         ["Hello.", "Extra <b> & more."])
        make_epub(path, [("a.xhtml", xhtml("<p>One.</p><!-- <![CDATA[ --><p>Two.</p><!-- ]]> -->"))])
        self.assertEqual([p.text for p in read_document(path, "book.epub").paragraphs], ["One.", "Two."])

    def header(self, ppr="", rpr="", words="Secret head", table=""):
        styles = DEFAULT_STYLES.replace("</w:styles>", (
            '<w:style w:type="paragraph" w:styleId="Ghost"><w:rPr><w:vanish/></w:rPr></w:style>'
            '<w:style w:type="character" w:styleId="GhostRun"><w:rPr><w:vanish/></w:rPr></w:style>'
            '<w:style w:type="paragraph" w:styleId="Listed"><w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr>'
            '</w:style>'
            '<w:style w:type="table" w:styleId="GhostTable"><w:rPr><w:vanish/></w:rPr></w:style></w:styles>'))
        rels = DOC_RELS.replace("</Relationships>",
                                f'<Relationship Id="rId8" Type="{REL}header" Target="header1.xml"/></Relationships>')
        path = self.path("book.docx")
        make_docx(path, ["Text."], styles_xml=styles, doc_rels=rels, extra_parts={"word/header1.xml": (
            f'<w:hdr xmlns:w="{W_NS}">{table}<w:p><w:pPr>{ppr}</w:pPr><w:r><w:rPr>{rpr}</w:rPr><w:t>{words}</w:t></w:r>'
            '</w:p></w:hdr>')})
        return [text for _where, text in read_document(path, "book.docx", headers_footers=True).header_footer]

    def test_header_words_a_style_hides_or_numbers_are_not_plain_text(self):
        self.assertEqual(self.header(), ["Secret head"])
        self.assertEqual(self.header('<w:pStyle w:val="Listed"/><w:numPr><w:numId w:val="0"/></w:numPr>'),
                         ["Secret head"])   # numbering switched off for this paragraph
        for ppr, rpr in (('<w:pStyle w:val="Ghost"/>', ""), ("", '<w:rStyle w:val="GhostRun"/>'),
                         ('<w:pStyle w:val="Listed"/>', ""), ('<w:numPr><w:numId w:val="4"/></w:numPr>', "")):
            with self.subTest(ppr + rpr):
                self.assertEqual(self.header(ppr, rpr), [None])

    def test_an_empty_numbered_header_line_still_shows_a_number(self):
        self.assertEqual(self.header(words=""), [])
        for ppr in '<w:pStyle w:val="Listed"/>', '<w:numPr><w:numId w:val="4"/></w:numPr>':
            with self.subTest(ppr):
                self.assertEqual(self.header(ppr, words=""), [None])

    def test_header_words_in_a_table_whose_style_may_hide_them_are_not_plain_text(self):
        table = ('<w:tbl><w:tblPr><w:tblStyle w:val="GhostTable"/></w:tblPr><w:tr><w:tc><w:p><w:r><w:t>In the table</w:t></w:r></w:p>'
                 '</w:tc></w:tr></w:tbl>')
        self.assertEqual(self.header(table=table), [None, "Secret head"])

    def test_one_word_field_is_counted_once(self):
        mark = '<w:r><w:fldChar w:fldCharType="{}"/></w:r>'
        path = self.path("book.docx")
        make_docx(path, ["<w:p>" + mark.format("begin") + "<w:r><w:instrText>REF a</w:instrText></w:r>"
                         + mark.format("separate") + "<w:r><w:t>page 4</w:t></w:r>" + mark.format("end") + "</w:p>"])
        notes = " ".join(f.message for f in read_document(path, "book.docx").findings)
        self.assertIn("contains 1 field(s)", notes)

    def test_a_strict_word_file_says_how_to_save_it(self):
        path = self.path("book.docx")
        make_docx(path, ["Text."], extra_parts={"_rels/.rels": ROOT_RELS.replace(
            REL, "http://purl.oclc.org/ooxml/officeDocument/relationships/")})
        result = read_document(path, "book.docx")
        self.assertIsNone(result.paragraphs)
        self.assertEqual([f.kind for f in result.findings], ["Unsupported document"])
        self.assertIn("Save it from Word as a normal Word Document", result.findings[0].message)


class Report(BookTestCase):
    def test_a_wrapped_excerpt_line_may_begin_with_a_label_word(self):
        text = "\n".join(["DIFFERENCES", "-" * 78, "[D1] Changed passage", '    Expected: "The book was',
                          "    Removed from the shelf, the", '    Chapter [[old]] one."', '    Actual: "x"',
                          "    Changed words: 1"])
        self.assertEqual(rv.excerpts(text, 3), ("The book was Removed from the shelf, the Chapter [[old]] one.", "x"))
        self.assertEqual([s.start[0] for s in rv.marks(text) if s.tag == "changed-expected"], [6])

    def test_a_wrapped_excerpt_line_may_begin_with_actual(self):
        text = "\n".join(["DIFFERENCES", "-" * 78, "[D1] Changed passage", '    Expected: "He said the',
                          '    Actual: [[cost]] was high."', '    Actual: "x"'])
        self.assertEqual(rv.excerpts(text, 3), ("He said the Actual: [[cost]] was high.", "x"))
        self.assertEqual([s.start[0] for s in rv.marks(text) if s.tag == "changed-expected"], [5])

    def test_a_wrapped_title_with_a_year_is_not_another_chapter(self):
        text = "\n".join(["CHAPTER OVERVIEW", "-" * 78,
                          "    1. Part One: A Record of the Harbour Families and Their Boats, Winter to",
                          "       1912. The Keeper  -  text matches", "   12. Last  -  text matches"])
        chapters = rv.outline(text).chapters
        self.assertEqual([c.status for c in chapters], ["ok", "ok"])
        self.assertTrue(chapters[0].label.endswith("1912. The Keeper"), chapters[0].label)

    def test_the_plan_does_not_promise_fewer_checks_than_may_run(self):
        book = types.SimpleNamespace(name="book", paragraphs=["x"], warnings=[])
        with mock.patch.object(ai, "shared_tokens", return_value=200_000), \
                mock.patch.object(ai, "month_line", return_value="month"), \
                mock.patch.object(ai.cc, "Budget"), mock.patch.object(ai, "usage_log"):
            plan = ai.render_plan(book, None, ["a", "b", "c", "d"], ai.DEFAULT_MODEL, 5.0)
            nothing = ai.render_plan(book, None, ["a", "b", "c", "d"], ai.DEFAULT_MODEL, 0.01)
        self.assertIn("sure to cover 1 of the 4 checks", plan)
        self.assertNotIn("at most", plan)
        self.assertIn("Nothing can be sent with this cap", nothing)
        self.assertNotIn("sure to cover", nothing)
        self.assertNotIn("raise --max-dollars", plan)


class Prices(BookTestCase):
    def test_a_price_for_a_dated_model_name_is_found(self):
        with mock.patch.dict(ai.cc.PRICES):
            ai.cc.add_prices({"prices": {"claude-new-4-5-20251001": [1, 5, 1.25, 0.1]}})
            self.assertEqual(ai.cc.price_for("claude-new-4-5-20251001"), (1.0, 5.0, 1.25, 0.1))
        self.assertEqual(ai.cc.price_for("claude-opus-5-5-20260922"), ai.cc.PRICES["claude-opus-5-5"])
