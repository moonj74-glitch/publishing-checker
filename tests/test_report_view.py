"""The window's navigator, colour marks and banner (display only; no Tkinter)."""

from publishing_checker import report_view as rv
from publishing_checker.check import run_check
from publishing_checker.report import render

from .helpers import CHAPTERS, BookTestCase, book_lines

DRAWING = "<w:r><w:drawing/></w:r>"


def segment(lines, span):
    (l1, c1), (l2, c2) = span.start, span.end
    if l1 == l2:
        return lines[l1 - 1][c1:c2]
    return "\n".join([lines[l1 - 1][c1:]] + lines[l1:l2 - 1] + [lines[l2 - 1][:c2]])


class ReportView(BookTestCase):
    def report(self, lines, manifest=None):
        result = self.check_txt(lines, manifest)
        return result, render(result)

    def assert_spans_valid(self, text):
        lines = text.split("\n")
        for span in rv.marks(text):
            (l1, c1), (l2, c2) = span.start, span.end
            self.assertTrue(1 <= l1 <= l2 <= len(lines), span)
            self.assertTrue(0 <= c1 <= len(lines[l1 - 1]) and 0 <= c2 <= len(lines[l2 - 1]), span)
            self.assertTrue((l1, c1) < (l2, c2), span)

    def test_pass_outline_and_banner(self):
        result, text = self.report(book_lines())
        outline = rv.outline(text)
        self.assertEqual([e.label for e in outline.sections], ["Summary", "Inputs checked", "Chapter overview"])
        self.assertEqual([e.status for e in outline.chapters], ["ok"] * len(CHAPTERS))
        self.assertEqual(outline.findings, [])
        lines = text.split("\n")
        for chapter, (heading, _body) in zip(outline.chapters, CHAPTERS):
            self.assertIn(heading, chapter.label)
            self.assertIn(heading, lines[chapter.line - 1])     # points at its overview row
        title, details = rv.banner(result, 1.25)
        self.assertIn("PASS", title)
        self.assertNotIn("LIMITED", title)
        self.assertIn(f"{len(CHAPTERS)} chapters", details)
        self.assertIn("0 differences", details)
        self.assertIn("checked in 1.2 s", details)
        tags = {s.tag for s in rv.marks(text)}
        self.assertIn("result-pass", tags)
        self.assertIn("overview-ok", tags)
        self.assert_spans_valid(text)

    def test_differences_outline_points_chapters_at_their_first_finding(self):
        lines = book_lines()
        changed = CHAPTERS[1][1][0]
        lines[lines.index(changed)] = changed.replace("noon", "dawn")
        result, text = self.report(lines)
        outline = rv.outline(text)
        report_lines = text.split("\n")
        [finding] = outline.findings
        self.assertEqual(finding.kind, "difference")
        self.assertTrue(report_lines[finding.line - 1].startswith("[D1] "))
        self.assertEqual(finding.detail, CHAPTERS[1][0])
        second = outline.chapters[1]
        self.assertEqual(second.status, "attention")
        self.assertEqual(second.line, finding.line)              # jumps to the difference
        self.assertEqual(outline.chapters[0].status, "ok")
        spans = rv.marks(text)
        expected = [s for s in spans if s.tag == "changed-expected"]
        actual = [s for s in spans if s.tag == "changed-actual"]
        self.assertEqual([segment(report_lines, s) for s in expected], ["[[noon]]"])
        self.assertEqual([segment(report_lines, s) for s in actual], ["[[dawn]]"])
        title, details = rv.banner(result)
        self.assertIn("DIFFERENCES FOUND", title)
        self.assertIn("1 difference (1 in a protected chapter) ·", details)
        self.assert_spans_valid(text)

    def test_error_and_limited_banners(self):
        result, text = self.report(book_lines(), self.path("missing.json"))
        self.assertIn("CHECK INCOMPLETE", rv.banner(result)[0])
        self.assertIn("result-error", {s.tag for s in rv.marks(text)})
        self.assertEqual([e.kind for e in rv.outline(text).findings][:1], ["error"])
        self.assert_spans_valid(text)

        manifest = self.make_book()
        lines = book_lines()
        lines[1] = f"<w:p><w:r><w:t>{lines[1]}</w:t></w:r>{DRAWING}</w:p>"
        result = run_check(manifest, self.write_docx("book.docx", lines))
        text = render(result)
        title, details = rv.banner(result)
        self.assertIn("LIMITED COVERAGE", title)
        self.assertIn("not checked", details)
        self.assertIn("result-pass-limited", {s.tag for s in rv.marks(text)})
        self.assert_spans_valid(text)

    def test_marks_follow_a_segment_across_a_wrapped_line(self):
        text = "\n".join([
            "[D1] Changed passage",
            "    Expected: \"one two three four five six seven [[eight nine ten eleven",
            "    twelve]] thirteen\"",
            "    Actual:   \"one two three [[x]] four\"",
            "    Changed \"[[not an excerpt]]\" in a description",
            "",
            "    Expected order: [[ignored]]",
        ])
        lines = text.split("\n")
        spans = [s for s in rv.marks(text) if s.tag.startswith("changed-")]
        self.assertEqual([(s.tag, segment(lines, s)) for s in spans], [
            ("changed-expected", "[[eight nine ten eleven\n    twelve]]"),
            ("changed-actual", "[[x]]"),
        ])

    def test_long_chapter_heading_wraps_in_the_overview(self):
        long_heading = "Chapter 1: " + "A very long chapter title that goes on " * 3
        chapters = [(long_heading.strip(), CHAPTERS[0][1])] + CHAPTERS[1:]
        manifest = self.make_book(chapters)
        _result, text = self.report(book_lines(chapters), manifest)
        first = rv.outline(text).chapters[0]
        self.assertEqual(first.status, "ok")
        self.assertIn("goes on", first.label)
        self.assertEqual(first.detail, "text matches")
        self.assert_spans_valid(text)

    def test_tk_index_counts_characters_above_ffff_for_tk_8_6(self):
        lines = ["a\U0001F600b[[x]]"]
        self.assertEqual(rv.tk_index(lines, (1, 3), wide_astral=False), "1.3")
        self.assertEqual(rv.tk_index(lines, (1, 3), wide_astral=True), "1.4")
        self.assertEqual(rv.tk_index(lines, (1, 1), wide_astral=True), "1.1")


class BookMap(BookTestCase):
    def test_blocks_share_the_strip_and_keep_every_chapter_visible(self):
        layout = rv.book_map_layout(3, 300)
        self.assertEqual(layout, [(0, 98), (100, 198), (200, 298)])
        self.assertEqual([rv.block_at(layout, x, 300) for x in (-1, 0, 99, 100, 299, 300, 301)],
                         [None, 0, 0, 1, 2, 2, None])
        many = rv.book_map_layout(256, 400, start=80)
        self.assertEqual(len(many), 256)
        self.assertTrue(all(right > left for left, right in many))          # at least 1 pixel each
        self.assertTrue(all(a[1] <= b[0] for a, b in zip(many, many[1:])))  # no overlaps
        self.assertEqual(rv.book_map_layout(0, 400), [])
        self.assertEqual(rv.book_map_layout(3, 0), [(0, 1), (1, 2), (2, 3)])  # before the window is drawn


class ComparisonCard(BookTestCase):
    def test_excerpts_join_wrapped_lines_and_drop_the_quotes(self):
        text = "\n".join([
            "[D1] Changed passage",
            "    Chapter: \"Chapter 1\" (manifest entry 1)",
            "    Expected: \"one two three four five six seven [[eight nine ten eleven",
            "    twelve]] thirteen\"",
            "    Actual:   \"one two three [[x]] four\"",
            "    Changed \"a\" to \"b\"",
            "",
            "[D2] Missing passage",
            "    Expected: \"Gone.\"",
            "",
        ])
        expected, actual = rv.excerpts(text, 1)
        self.assertEqual(expected, "one two three four five six seven [[eight nine ten eleven twelve]] thirteen")
        self.assertEqual(actual, "one two three [[x]] four")
        self.assertEqual(rv.excerpts(text, 8), ("Gone.", ""))
        self.assertEqual(rv.excerpts(text, 2), ("", ""))          # not a finding header
        self.assertEqual(rv.excerpts(text, 99), ("", ""))

    def test_segments_mark_exactly_the_changed_text(self):
        self.assertEqual(rv.segments('sell it [[—]] not'), [("sell it ", False), ("—", True), (" not", False)])
        self.assertEqual(rv.segments("[[all]]"), [("all", True)])
        self.assertEqual(rv.segments("plain"), [("plain", False)])
        self.assertEqual(rv.segments("open [[only"), [("open [[only", False)])
        self.assertEqual(rv.segments(""), [])

    def test_real_report_excerpts(self):
        lines = book_lines()
        changed = CHAPTERS[1][1][0]
        lines[lines.index(changed)] = changed.replace("noon", "dawn")
        text = render(self.check_txt(lines))
        finding = rv.outline(text).findings[0]
        expected, actual = rv.excerpts(text, finding.line)
        self.assertIn(("noon", True), rv.segments(expected))
        self.assertIn(("dawn", True), rv.segments(actual))


class SegmentsWithBrackets(BookTestCase):
    def test_changed_fragment_ending_in_a_bracket(self):
        from publishing_checker.report_view import segments
        self.assertEqual(segments("late again.[[[footnote]]] now"),
                         [("late again.", False), ("[footnote]", True), (" now", False)])
        self.assertEqual(segments("a [[x]]] b"), [("a ", False), ("x]", True), (" b", False)])
        self.assertEqual(segments("a [[x]] b"), [("a ", False), ("x", True), (" b", False)])
