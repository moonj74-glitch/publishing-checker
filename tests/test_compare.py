"""Comparison behaviour on artificial books (plain-text inputs)."""

import unittest

from publishing_checker.check import run_check
from publishing_checker.compare import Unit, consistency_guard, pinpoint
from publishing_checker.findings import DIFFERENCE, NOTE, Paragraph

from .helpers import CHAPTERS, BookTestCase, book_lines


class CleanBook(BookTestCase):
    def test_clean_book_passes(self):
        self.assertPass(self.check_txt(book_lines()))

    def test_legitimate_repeated_paragraph_stays_clean(self):
        # "She made tea, as she always did." is in chapter 1 AND chapter 3.
        result = self.check_txt(book_lines())
        self.assertPass(result)
        # ... and repeated inside one chapter too.
        chapters = [(CHAPTERS[0][0], CHAPTERS[0][1] + ["The ferry was late again."])] + CHAPTERS[1:]
        manifest = self.make_book(chapters)
        self.assertPass(self.check_txt(book_lines(chapters), manifest))

    def test_whitespace_and_unicode_layout_variation_passes(self):
        lines = book_lines()
        lines[1] = "Anna opened the\tshutters  and looked\nat the grey water.  "   # tab, nbsp, wrap
        lines[2] = "The fer­ry was late again."                                   # soft hyphen
        text = "﻿" + "\r\n\r\n\r\n".join(lines) + "\r\n"                          # BOM + CRLF + extra blank lines
        manifest = self.make_book()
        path = self.write_text("book.txt", text)
        self.assertPass(run_check(manifest, path))

    def test_decomposed_accents_compare_equal(self):
        chapters = [(CHAPTERS[0][0], ["Café at dawn."])] + CHAPTERS[1:]
        manifest = self.make_book(chapters)
        lines = book_lines(chapters)
        lines[1] = "Café at dawn."   # e + combining acute accent (NFD)
        self.assertPass(self.check_txt(lines, manifest))

    def test_sources_that_include_heading(self):
        manifest = self.make_book(include_heading=True)
        self.assertPass(self.check_txt(book_lines(), manifest))

    def test_each_line_paragraph_mode(self):
        manifest = self.make_book(extra={"txt_paragraph_breaks": "each_line"})
        path = self.write_text("book.txt", "\n".join(book_lines()) + "\n")
        self.assertPass(run_check(manifest, path))

    def test_front_matter_source(self):
        self.write_paragraphs("sources/front.txt", ["THE LIGHTHOUSE", "A novel"])
        manifest = self.make_book(extra={"front_matter_source": "sources/front.txt"})
        self.assertPass(self.check_txt(["THE LIGHTHOUSE", "A novel"] + book_lines(), manifest))
        result = self.check_txt(["THE LIGHTHOUSE"] + book_lines(), manifest)
        self.assertDifferences(result, "Missing passage")


class Differences(BookTestCase):
    def test_missing_chapter(self):
        result = self.check_txt(book_lines(CHAPTERS[:1] + CHAPTERS[2:]))
        self.assertDifferences(result, "Missing chapter")
        missing = [f for f in result.findings if f.kind == "Missing chapter"][0]
        self.assertTrue(missing.protected)  # chapter 2 is protected in the default book
        self.assertIn("ch2.txt", missing.source)

    def test_duplicated_chapter(self):
        lines = book_lines() + [CHAPTERS[1][0]] + CHAPTERS[1][1]
        result = self.check_txt(lines)
        self.assertDifferences(result, "Duplicated chapter")

    def test_repeated_heading_with_other_text(self):
        lines = book_lines() + [CHAPTERS[0][0], "Something new."]
        self.assertDifferences(self.check_txt(lines), "Repeated chapter heading")

    def test_duplicate_paragraph_beyond_source_count(self):
        lines = book_lines()
        lines.insert(3, "The ferry was late again.")
        result = self.check_txt(lines)
        self.assertDifferences(result, "Duplicated passage")
        dup = [f for f in result.findings if f.kind == "Duplicated passage"][0]
        self.assertIn("paragraph 4", dup.manuscript)

    def test_repeated_paragraph_one_copy_too_many(self):
        # Approved twice (ch1 + ch3); a third copy must be reported.
        lines = book_lines()
        lines.append("She made tea, as she always did.")
        result = self.check_txt(lines)
        self.assertDifferences(result, "Duplicated passage")
        self.assertIn("3 times in the manuscript but 2 time(s)",
                      " ".join(" ".join(f.details) for f in result.findings))

    def test_changed_protected_passage(self):
        lines = book_lines()
        lines[6] = "“I have come about the lighthouse,” he whispered."
        result = self.check_txt(lines)
        self.assertDifferences(result, "Changed passage")
        changed = [f for f in result.findings if f.kind == "Changed passage"][0]
        self.assertTrue(changed.protected)
        self.assertIn('"said"', changed.details[0])
        self.assertIn('"whispered"', changed.details[0])

    def test_wrong_order(self):
        result = self.check_txt(book_lines(order=[0, 2, 1]))
        self.assertDifferences(result, "Wrong chapter order")
        self.assertEqual([f.kind for f in result.findings if f.severity == DIFFERENCE], ["Wrong chapter order"])

    def test_wording_and_punctuation_changes_are_not_normalized(self):
        variants = {
            1: "Anna opened the shutters and looked at the gray water.",          # spelling
            2: "The ferry was late again!",                                        # punctuation
            3: "she made tea, as she always did.",                                 # case
            6: "\"I have come about the lighthouse,\" he said.",                   # straight quotes
            9: "The ferry came in at last, lit from stem-to-stern.",              # hyphen vs space
        }
        for index, text in variants.items():
            with self.subTest(index=index):
                lines = book_lines()
                lines[index] = text
                self.assertDifferences(self.check_txt(lines), "Changed passage")

    def test_missing_and_added_passages(self):
        lines = book_lines()
        del lines[2]
        self.assertDifferences(self.check_txt(lines), "Missing passage")
        lines = book_lines()
        lines.insert(2, "A brand new paragraph nobody approved.")
        self.assertDifferences(self.check_txt(lines), "Added passage")

    def test_text_after_last_chapter_is_reported(self):
        lines = book_lines() + ["THE END", "Acknowledgements go here."]
        self.assertDifferences(self.check_txt(lines), "Added passage")

    def test_text_before_first_chapter_without_front_matter(self):
        result = self.check_txt(["Contents", "Chapter 1"] + book_lines())
        self.assertDifferences(result, "Added passage")

    def test_misplaced_passage(self):
        lines = book_lines()
        moved = lines.pop(2)          # from chapter 1 ...
        lines.insert(9, moved)        # ... into chapter 3
        result = self.check_txt(lines)
        self.assertDifferences(result, "Missing passage", "Misplaced passage")

    def test_paragraph_break_difference(self):
        lines = book_lines()
        lines[1:3] = [lines[1] + " " + lines[2]]
        self.assertDifferences(self.check_txt(lines), "Paragraph break difference")

    def test_altered_heading_is_missing_chapter_with_hint(self):
        lines = book_lines()
        lines[4] = "CHAPTER 2 - THE VISITOR"
        result = self.check_txt(lines)
        self.assertDifferences(result, "Missing chapter")
        self.assertIn("Possible altered heading", self.kinds(result, NOTE))

    def test_changed_plus_added_in_one_block_are_both_reported(self):
        # Regression: a replaced block of unequal size must report both parts.
        lines = book_lines()
        lines[2:3] = ["The ferry was very late again.", "An inserted sentence."]
        result = self.check_txt(lines)
        self.assertDifferences(result, "Changed passage", "Added passage")


class Helpers(unittest.TestCase):
    def test_pinpoint_shows_invisible_changes(self):
        _, _, summary = pinpoint("a,b", "a;b")
        self.assertIn("U+002C", summary)
        self.assertIn("U+003B", summary)
        _, _, summary = pinpoint("he said it.", "he whispered it.")
        self.assertEqual(summary, 'Changed "said" to "whispered"')
        _, _, summary = pinpoint("ab", "a b")
        self.assertIn("(nothing)", summary)
        self.assertIn("(a space)", summary)

    def test_guard_catches_disagreement(self):
        units = [Unit(0, "front", None, "", False, []),
                 Unit(1, "c1", "H", "s", False, [Paragraph("x", "p1")])]
        same = [Paragraph("H", "p1"), Paragraph("x", "p2")]
        other = [Paragraph("H", "p1"), Paragraph("y", "p2")]
        self.assertIsNone(consistency_guard(units, same, []))
        self.assertIsNotNone(consistency_guard(units, other, []))   # would-be false PASS


if __name__ == "__main__":
    unittest.main()
