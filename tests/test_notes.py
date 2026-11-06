"""Native Word footnotes and endnotes (1.6.0): compared, never a false PASS."""

import os

from publishing_checker import notes
from publishing_checker.check import run_check
from publishing_checker.compare import _show
from publishing_checker.findings import ERROR, NOTE
from publishing_checker.presentation import safe_text
from publishing_checker.readers import read_document
from publishing_checker.report import render as render_report

from .docx_builder import make_docx_with_notes, note_ref
from .helpers import CHAPTERS, BookTestCase, book_lines

SENTENCE = "The ferry was late again."
NOTE_1 = "Harbour records, 1890, page 12."
NOTE_2 = "The ferry timetable changed in 1891."


def with_ref(text: str, number, kind="footnote") -> str:
    """A paragraph whose text is followed directly by a note reference."""
    return f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r>{note_ref(number, kind)}</w:p>'


class NoteBook(BookTestCase):
    """Chapter 1 has a footnote after its second paragraph (approved .docx sources)."""

    def make_sources(self, note=NOTE_1, kind="footnote"):
        manifest = self.make_book(fmt="docx")
        body = list(CHAPTERS[0][1])
        body[1] = with_ref(SENTENCE, 1, kind)
        kw = {f"{kind}s": {1: [note]}}
        make_docx_with_notes(self.path("sources", "ch1.docx"), body, **kw)
        return manifest

    def manuscript(self, number=5, note=NOTE_1, kind="footnote", lines=None, name="book.docx", **extra):
        """The assembled book; its note is numbered differently, as after joining chapters."""
        lines = list(lines or book_lines())
        lines[2] = with_ref(SENTENCE, number, kind)
        kw = {f"{kind}s": {number: [note]}}
        kw.update(extra)
        path = self.path(name)
        make_docx_with_notes(path, lines, **kw)
        return path


class Compared(NoteBook):
    def test_matching_notes_pass_even_when_renumbered(self):
        manifest = self.make_sources()
        result = run_check(manifest, self.manuscript(number=7))
        self.assertPass(result)
        messages = [f.message for f in result.findings if f.severity == NOTE and "footnote" in f.message]
        self.assertTrue(any("contains 1 footnote." in m for m in messages), messages)

    def test_reader_places_the_note_after_its_paragraph(self):
        path = self.manuscript()
        paragraphs = read_document(path, "book.docx").paragraphs
        texts = [p.text for p in paragraphs]
        i = texts.index(SENTENCE + notes.reference("footnote"))
        self.assertEqual(texts[i + 1], notes.prefix("footnote") + NOTE_1)
        self.assertEqual(paragraphs[i + 1].location, "footnote to paragraph 3")
        # body paragraph numbers do not count note paragraphs
        self.assertEqual(paragraphs[i + 2].location, "paragraph 4")

    def test_changed_note_text_is_a_difference_shown_readably(self):
        manifest = self.make_sources()
        result = run_check(manifest, self.manuscript(note="Harbour records, 1890, page 21."))
        self.assertDifferences(result, "Changed passage")
        report = render_report(result)
        self.assertIn("Manuscript: book.docx, footnote to paragraph 3", report)
        self.assertIn("note text] Harbour records, 1890, page [[21]].", report)
        self.assertNotIn("\\u200B", report)
        self.assertNotIn("​", report)

    def test_missing_note_is_a_difference(self):
        manifest = self.make_sources()
        lines = book_lines()
        path = self.path("book.docx")
        make_docx_with_notes(path, lines, footnotes={})
        self.assertDifferences(run_check(manifest, path))

    def test_reference_moved_within_its_paragraph_is_a_difference(self):
        manifest = self.make_sources()
        lines = book_lines()
        lines[2] = (f'<w:p><w:r><w:t xml:space="preserve">The ferry</w:t></w:r>{note_ref(3)}'
                    '<w:r><w:t xml:space="preserve"> was late again.</w:t></w:r></w:p>')
        path = self.path("book.docx")
        make_docx_with_notes(path, lines, footnotes={3: [NOTE_1]})
        self.assertDifferences(run_check(manifest, path))

    def test_space_before_the_reference_is_compared(self):
        manifest = self.make_sources()
        lines = book_lines()
        lines[2] = with_ref(SENTENCE + " ", 3)
        path = self.path("book.docx")
        make_docx_with_notes(path, lines, footnotes={3: [NOTE_1]})
        self.assertDifferences(run_check(manifest, path))

    def test_footnote_turned_into_endnote_is_a_difference(self):
        manifest = self.make_sources()
        self.assertDifferences(run_check(manifest, self.manuscript(kind="endnote")))

    def test_endnotes_compare_like_footnotes(self):
        manifest = self.make_sources(kind="endnote")
        self.assertPass(run_check(manifest, self.manuscript(kind="endnote", number=40)))

    def test_two_notes_in_one_paragraph_keep_their_order(self):
        manifest = self.make_book(fmt="docx")
        body = list(CHAPTERS[0][1])
        two = (f'<w:p><w:r><w:t>The ferry</w:t></w:r>{note_ref(1)}'
               f'<w:r><w:t xml:space="preserve"> was late again.</w:t></w:r>{note_ref(2)}</w:p>')
        body[1] = two
        make_docx_with_notes(self.path("sources", "ch1.docx"), body, footnotes={1: [NOTE_1], 2: [NOTE_2]})
        lines = book_lines()
        lines[2] = two.replace('w:id="1"', 'w:id="8"').replace('w:id="2"', 'w:id="9"')
        same = self.path("same.docx")
        make_docx_with_notes(same, lines, footnotes={8: [NOTE_1], 9: [NOTE_2]})
        self.assertPass(run_check(manifest, same))
        swapped = self.path("swapped.docx")
        make_docx_with_notes(swapped, lines, footnotes={8: [NOTE_2], 9: [NOTE_1]})
        self.assertDifferences(run_check(manifest, swapped))

    def test_note_with_several_paragraphs(self):
        manifest = self.make_book(fmt="docx")
        body = list(CHAPTERS[0][1])
        body[1] = with_ref(SENTENCE, 1)
        make_docx_with_notes(self.path("sources", "ch1.docx"), body, footnotes={1: [NOTE_1, NOTE_2]})
        path = self.manuscript(footnotes={5: [NOTE_1, NOTE_2]})
        self.assertPass(run_check(manifest, path))
        texts = [p.text for p in read_document(path, "b").paragraphs]
        self.assertIn(notes.prefix("footnote", True) + NOTE_2, texts)
        merged = self.manuscript(name="merged.docx", footnotes={5: [NOTE_1 + " " + NOTE_2]})
        self.assertDifferences(run_check(manifest, merged))

    def test_word_files_with_only_separator_entries_are_unaffected(self):
        # Word writes a notes part with two separator entries even when there are no notes.
        manifest = self.make_book(fmt="docx")
        path = self.path("book.docx")
        make_docx_with_notes(path, book_lines(), footnotes={}, endnotes={})
        result = run_check(manifest, path)
        self.assertPass(result)
        self.assertFalse(any("footnote" in f.message for f in result.findings))

    def test_unreferenced_note_is_ignored_as_word_does(self):
        manifest = self.make_sources()
        self.assertPass(run_check(manifest, self.manuscript(footnotes={5: [NOTE_1], 99: ["Never shown."]})))


class NeverAFalsePass(NoteBook):
    def test_typed_imitation_of_a_note_never_matches_a_real_one(self):
        # Approved text typed by hand to look exactly like the markers in a report.
        chapters = [(CHAPTERS[0][0], [CHAPTERS[0][1][0], SENTENCE + "[footnote]",
                                      "[footnote text] " + NOTE_1] + CHAPTERS[0][1][2:])] + CHAPTERS[1:]
        manifest = self.make_book(chapters)
        result = run_check(manifest, self.manuscript())
        self.assertNotEqual(result.status, "PASS")
        self.assertNotEqual(result.exit_code, 0)

    def test_txt_manuscript_cannot_match_native_notes(self):
        manifest = self.make_sources()
        lines = book_lines()
        lines.insert(3, "Harbour records, 1890, page 12.")
        self.assertDifferences(self.check_txt(lines, manifest))

    def test_reference_without_note_text_is_an_error(self):
        manifest = self.make_sources()
        path = self.manuscript(footnotes={6: [NOTE_1]})   # reference 5 has no note
        result = run_check(manifest, path)
        self.assertIncomplete(result, "Native footnotes/endnotes")
        message = [f.message for f in result.findings if f.kind == "Native footnotes/endnotes"][0]
        self.assertIn("refers to footnote 5, but the file has no footnote text with that number", message)

    def test_reference_without_any_notes_part_is_an_error(self):
        manifest = self.make_sources()
        lines = book_lines()
        lines[2] = with_ref(SENTENCE, 1)
        self.assertIncomplete(run_check(manifest, self.write_docx("book.docx", lines)),
                              "Native footnotes/endnotes")

    def test_broken_notes_parts_are_errors(self):
        manifest = self.make_sources()
        for name, kw in [
            ("missing.docx", {"footnotes_xml": None, "endnotes": None}),
            ("root.docx", {"footnotes_xml": '<?xml version="1.0"?><w:endnotes xmlns:w="'
                           'http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>'}),
            ("dup.docx", {"footnotes_xml": '<?xml version="1.0"?><w:footnotes xmlns:w="'
                          'http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                          '<w:footnote w:id="5"><w:p/></w:footnote><w:footnote w:id="5"><w:p/></w:footnote>'
                          '</w:footnotes>'}),
        ]:
            with self.subTest(name):
                lines = book_lines()
                lines[2] = with_ref(SENTENCE, 5)
                path = self.path(name)
                if name == "missing.docx":   # relationship present, part absent
                    make_docx_with_notes(path, lines, footnotes={5: [NOTE_1]})
                    import zipfile
                    with zipfile.ZipFile(path) as zf:
                        items = [(i, zf.read(i)) for i in zf.infolist() if i.filename != "word/footnotes.xml"]
                    os.remove(path)
                    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
                        for info, data in items:
                            zf.writestr(info, data)
                else:
                    make_docx_with_notes(path, lines, **kw)
                self.assertIncomplete(run_check(manifest, path), "Native footnotes/endnotes")

    def test_reference_to_a_separator_or_twice_is_an_error(self):
        manifest = self.make_sources()
        for name, line in [("sep.docx", with_ref(SENTENCE, -1)),
                           ("twice.docx", with_ref(SENTENCE, 5).replace("</w:p>", note_ref(5) + "</w:p>"))]:
            with self.subTest(name):
                lines = book_lines()
                lines[2] = line
                path = self.path(name)
                make_docx_with_notes(path, lines, footnotes={5: [NOTE_1]})
                self.assertIncomplete(run_check(manifest, path), "Native footnotes/endnotes")

    def test_note_inside_a_note_is_an_error(self):
        manifest = self.make_sources()
        inner = f'<w:p><w:r><w:t>{NOTE_1}</w:t></w:r>{note_ref(6)}</w:p>'
        path = self.manuscript(footnotes={5: [inner], 6: [NOTE_2]})
        self.assertIncomplete(run_check(manifest, path), "Native footnotes/endnotes")

    def test_hidden_or_tracked_note_text_is_an_error(self):
        manifest = self.make_sources()
        hidden = (f'<w:p><w:r><w:t xml:space="preserve">{NOTE_1}</w:t></w:r>'
                  '<w:r><w:rPr><w:vanish/></w:rPr><w:t>secret</w:t></w:r></w:p>')
        self.assertIncomplete(run_check(manifest, self.manuscript(name="h.docx", footnotes={5: [hidden]})),
                              "Hidden text")
        tracked = (f'<w:p><w:r><w:t xml:space="preserve">{NOTE_1}</w:t></w:r>'
                   '<w:del w:id="1" w:author="x"><w:r><w:delText>old</w:delText></w:r></w:del></w:p>')
        self.assertIncomplete(run_check(manifest, self.manuscript(name="t.docx", footnotes={5: [tracked]})),
                              "Tracked changes")

    def test_text_in_unrecognised_note_content_is_never_lost(self):
        manifest = self.make_sources()
        odd = (f'<w:p><w:r><w:t xml:space="preserve">{NOTE_1}</w:t></w:r>'
               '<w:foo><w:r><w:t>extra words</w:t></w:r></w:foo></w:p>')
        result = run_check(manifest, self.manuscript(footnotes={5: [odd]}))
        self.assertIncomplete(result, "Omitted text")

    def test_picture_in_a_note_limits_coverage(self):
        manifest = self.make_sources()
        pic = f'<w:p><w:r><w:t>{NOTE_1}</w:t></w:r><w:r><w:drawing/></w:r></w:p>'
        make_docx_with_notes(self.path("sources", "ch1.docx"),
                             [CHAPTERS[0][1][0], with_ref(SENTENCE, 1)] + CHAPTERS[0][1][2:],
                             footnotes={1: [pic]})
        result = run_check(manifest, self.manuscript(footnotes={5: [pic]}))
        self.assertEqual(result.status, "PASS (LIMITED COVERAGE)",
                         [f"{f.severity}: {f.kind}: {f.message}" for f in result.findings])

    def test_errors_in_notes_never_count_as_pass(self):
        manifest = self.make_sources()
        result = run_check(manifest, self.manuscript(footnotes={6: [NOTE_1]}))
        self.assertTrue(any(f.severity == ERROR for f in result.findings))
        self.assertTrue(render_report(result).rstrip().endswith("RESULT: ERROR"))


class Display(BookTestCase):
    def test_markers_display_as_plain_brackets(self):
        self.assertEqual(safe_text("late" + notes.reference("endnote") + " again"), "late[endnote] again")
        self.assertEqual(safe_text(notes.prefix("footnote", True) + "x"), "[footnote text, continued] x")
        self.assertIn("[footnote]", _show(notes.reference("footnote")))
        # an ordinary zero-width space elsewhere is still made visible
        self.assertEqual(safe_text("a​b"), "a\\u200Bb")


class HeadingNotes(BookTestCase):
    """A chapter heading carrying its own note ("This chapter first appeared in ...")."""

    HEADING = CHAPTERS[0][0]
    ORIGIN = "First published in The Harbour Review, 1999."

    def sources(self, include_heading=True, with_note=True):
        manifest = self.make_book(fmt="docx", include_heading=include_heading)
        first = with_ref(self.HEADING, 1) if with_note else self.HEADING
        blocks = ([first] if include_heading else []) + CHAPTERS[0][1]
        make_docx_with_notes(self.path("sources", "ch1.docx"), blocks,
                             footnotes={1: [self.ORIGIN]} if with_note else {})
        return manifest

    def manuscript(self, note=ORIGIN):
        lines = book_lines()
        lines[0] = with_ref(self.HEADING, 4)
        path = self.path("book.docx")
        make_docx_with_notes(path, lines, footnotes={4: [note]})
        return path

    def test_heading_note_is_compared_when_files_start_with_their_heading(self):
        manifest = self.sources()
        self.assertPass(run_check(manifest, self.manuscript()))
        changed = run_check(manifest, self.manuscript(note="First published in The Harbour Review, 2001."))
        self.assertDifferences(changed, "Changed passage")

    def test_heading_note_missing_from_the_approved_file_never_passes(self):
        manifest = self.sources(with_note=False)
        result = run_check(manifest, self.manuscript())
        self.assertNotEqual(result.exit_code, 0)
        self.assertIn("Heading with a note", self.kinds(result, NOTE))

    def test_heading_note_with_manifest_headings_only_explains_itself(self):
        manifest = self.sources(include_heading=False, with_note=False)
        result = run_check(manifest, self.manuscript())
        self.assertNotEqual(result.exit_code, 0)
        hint = [f for f in result.findings if f.kind == "Heading with a note"]
        self.assertTrue(hint and "starts with its heading" in hint[0].details[0], hint)

    def test_editor_suggests_the_heading_without_the_note_mark(self):
        from publishing_checker.manifest_builder import ChapterDraft, Draft, suggest_headings
        self.sources()
        draft = Draft(sources_include_heading=True,
                      chapters=[ChapterDraft(source=self.path("sources", "ch1.docx"), heading="")])
        self.assertEqual(suggest_headings(draft)[0][0], self.HEADING)
