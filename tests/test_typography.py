"""Quote/dash/ellipsis-only differences are named in the report, never accepted."""

from __future__ import annotations

import os
import tempfile
import unittest

from publishing_checker import typography
from publishing_checker.check import run_check
from publishing_checker.report import render
from publishing_checker.report_view import banner, outline


class StyleOnly(unittest.TestCase):
    def test_typographic_variants(self):
        pairs = [
            ('"Seven lights," she said.', "“Seven lights,” she said."),
            ("Mara's lamp", "Mara’s lamp"),
            ("'Keep it,' he wrote.", "‘Keep it,’ he wrote."),
            ("Do not sell it - not for any price.", "Do not sell it—not for any price."),
            ("Do not sell it -- not for any price.", "Do not sell it — not for any price."),
            ("pages 4-7", "pages 4–7"),
            ("And then...", "And then…"),
            ("And then. . .", "And then…"),
        ]
        for expected, actual in pairs:
            with self.subTest(expected=expected):
                self.assertTrue(typography.style_only(expected, actual))
                self.assertTrue(typography.style_only(actual, expected))

    def test_real_edits_are_not_style(self):
        pairs = [
            ("Seven lights", "Seven lights"),                              # identical
            ('"Seven lights," she said.', "“Eight lights,” she said."),  # a word too
            ('"Seven lights," she said.', "Seven lights, she said."),        # quotes removed
            ("Mara's lamp", "Maras lamp"),                                   # apostrophe removed
            ("re-sign the lease", "resign the lease"),                       # hyphen removed
            ("And then...", "And then."),                                    # dots removed
            ("Do not sell it - not", "Do not sell it, not"),                 # dash became comma
            ("It is yours.", "It is yours!"),
            ("Seven", "seven"),
        ]
        for expected, actual in pairs:
            with self.subTest(expected=expected, actual=actual):
                self.assertFalse(typography.style_only(expected, actual))


class StraightForCurly(unittest.TestCase):
    """Jason's rule (1.8.0): curly quotes are the house style; straight ones where the approved
    text is curly are a typography mismatch, still a difference."""

    def test_straight_quotes_for_curly_are_flagged(self):
        pairs = [
            ("“Seven lights,” she said.", '"Seven lights," she said.'),
            ("Mara’s lamp", "Mara's lamp"),
            ("‘Keep it,’ he wrote.", "'Keep it,' he wrote."),
            ("“Seven lights,” she said.", "“Seven lights,\" she said."),       # one mark only
            ("“Do not sell it—not ever.”", '"Do not sell it - not ever."'),   # a dash differs too
        ]
        for expected, actual in pairs:
            with self.subTest(expected=expected):
                self.assertTrue(typography.straight_for_curly(expected, actual))

    def test_other_differences_are_not_flagged(self):
        pairs = [
            ('"Seven lights," she said.', "“Seven lights,” she said."),     # curly for straight
            ("“Seven lights,” she said.", "“Seven lights,” she said."),     # identical
            ("“Seven lights,” she said.", '"Eight lights," she said.'),     # a word too
            ("“Seven lights,” she said.", "Seven lights, she said."),       # quotes removed
            ("Do not sell it—not ever.", "Do not sell it - not ever."),     # dash only
            ("And then…", "And then..."),                                   # ellipsis only
        ]
        for expected, actual in pairs:
            with self.subTest(expected=expected, actual=actual):
                self.assertFalse(typography.straight_for_curly(expected, actual))


class InTheReport(unittest.TestCase):
    MANIFEST = ('{"manifest_version": 1, "sources_include_heading": false, "chapters": ['
                '{"heading": "Chapter 1", "source": "one.txt"},'
                '{"heading": "Chapter 2", "source": "two.txt", "protected": true}]}')
    ONE = 'She said, "Seven lights."\n\nThe tide was out.\n'
    TWO = "Do not sell it -- not for any price.\n\nKeep the lamp lit.\n"

    def check(self, manuscript: str):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (("manifest.json", self.MANIFEST), ("one.txt", self.ONE),
                               ("two.txt", self.TWO), ("book.txt", manuscript)):
                with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                    f.write(text)
            result = run_check(os.path.join(tmp, "manifest.json"), os.path.join(tmp, "book.txt"))
        return result, render(result)

    def test_style_only_changes_still_give_differences(self):
        book = ("Chapter 1\n\nShe said, “Seven lights.”\n\nThe tide was out.\n\n"
                "Chapter 2\n\nDo not sell it — not for any price.\n\nKeep the lamp lit.\n")
        result, text = self.check(book)
        self.assertEqual(result.status, "DIFFERENCES")
        self.assertEqual(text.rstrip().splitlines()[-1], "RESULT: DIFFERENCES")
        self.assertEqual([f.style_only for f in result.findings], [True, True])
        self.assertTrue(result.findings[1].protected)
        self.assertIn("All 2 differences have the same words and differ only", text)
        self.assertIn("Still a difference: punctuation is compared exactly.", text)
        self.assertIn("1 difference (quotes/dashes only)", text)
        title, details = banner(result)
        self.assertIn("2 differences (1 in a protected chapter; all quotes/dashes only)", details)
        # The chapter overview still parses as two chapters needing attention.
        self.assertEqual(len(outline(text).chapters), 2)

    def test_navigator_label(self):
        book = ("Chapter 1\n\nShe said, \u201cSeven lights.\u201d\n\nThe tide was in.\n\n"
                "Chapter 2\n\nDo not sell it -- not for any price.\n\nKeep the lamp lit.\n")
        result, text = self.check(book)
        labels = sorted(entry.label for entry in outline(text).findings)
        self.assertEqual(labels, ["[D1] Changed passage (quotes/dashes only)", "[D2] Changed passage"])

    def test_navigator_label_ignores_manuscript_text(self):
        # A manuscript paragraph that quotes the label's wording is not a label.
        fake = "Approved paragraph differs in the manuscript. " + typography.STYLE_ONLY.split(" (")[0]
        book = ("Chapter 1\n\nShe said, \"Seven lights.\"\n\nThe tide was out.\n\n" + fake + "\n\n"
                "Chapter 2\n\nDo not sell it -- not for any price.\n\nKeep the lamp lit.\n")
        result, text = self.check(book)
        self.assertEqual(result.status, "DIFFERENCES")
        self.assertEqual([f.kind for f in result.findings], ["Added passage"])
        self.assertIn(fake, " ".join(line.strip() for line in text.splitlines()))
        self.assertTrue(all("quotes/dashes" not in e.label for e in outline(text).findings))

    def test_mixed_changes_are_counted_separately(self):
        book = ("Chapter 1\n\nShe said, “Seven lights.”\n\nThe tide was in.\n\n"
                "Chapter 2\n\nDo not sell it -- not for any price.\n\nKeep the lamp lit.\n")
        result, text = self.check(book)
        self.assertEqual(result.status, "DIFFERENCES")
        self.assertEqual(sorted(f.style_only for f in result.findings), [False, True])
        self.assertIn("1 of the 2 differences has the same words and differs only", text)
        self.assertIn("2 differences (1 quotes/dashes only)", text)
        self.assertIn("1 quotes/dashes only", banner(result)[1])

    def test_real_edit_has_no_style_label(self):
        book = ("Chapter 1\n\nShe said, \"Eight lights.\"\n\nThe tide was out.\n\n"
                "Chapter 2\n\nDo not sell it -- not for any price.\n\nKeep the lamp lit.\n")
        result, text = self.check(book)
        self.assertEqual(result.status, "DIFFERENCES")
        self.assertFalse(any(f.style_only for f in result.findings))
        self.assertNotIn("quotes/dashes only", text)
        self.assertNotIn("Same words", text)
        self.assertNotIn("quotes/dashes", banner(result)[1])

    def test_straight_quotes_where_approved_is_curly_are_a_typography_mismatch(self):
        self.ONE = "She said, “Seven lights.” It was Mara’s lamp.\n\nThe tide was out.\n"
        book = ("Chapter 1\n\nShe said, \"Seven lights.\" It was Mara's lamp.\n\nThe tide was out.\n\n"
                "Chapter 2\n\n" + self.TWO)
        result, text = self.check(book)
        self.assertEqual(result.status, "DIFFERENCES")                  # never accepted as equal
        self.assertEqual(result.exit_code, 1)
        [finding] = result.findings
        self.assertTrue(finding.style_only)
        self.assertIn(typography.QUOTE_MISMATCH, finding.message)
        self.assertIn("Typography mismatch", text)
        # The original text is preserved: the curly and the straight marks are both shown as written.
        self.assertIn("“", finding.expected)
        self.assertIn("’", finding.expected)
        self.assertNotIn("“", finding.actual)
        self.assertIn('"', finding.actual)
        self.assertIn("(quotes/dashes only)", text)                    # the existing label is kept

    def test_curly_where_approved_is_straight_is_not_called_a_mismatch(self):
        book = ("Chapter 1\n\nShe said, “Seven lights.”\n\nThe tide was out.\n\n"
                "Chapter 2\n\n" + self.TWO)
        result, text = self.check(book)
        self.assertEqual(result.status, "DIFFERENCES")
        self.assertNotIn("Typography mismatch", text)

    def test_identical_curly_text_passes(self):
        self.ONE = "She said, “Seven lights.” It was Mara’s lamp.\n\nThe tide was out.\n"
        result, text = self.check("Chapter 1\n\n" + self.ONE + "\nChapter 2\n\n" + self.TWO)
        self.assertEqual(result.status, "PASS", text)
        self.assertNotIn("Typography mismatch", text)

    def test_identical_text_still_passes(self):
        book = "Chapter 1\n\n" + self.ONE + "\nChapter 2\n\n" + self.TWO
        result, text = self.check(book)
        self.assertEqual(result.status, "PASS", text)
        self.assertNotIn("quotes/dashes", text)


if __name__ == "__main__":
    unittest.main()
