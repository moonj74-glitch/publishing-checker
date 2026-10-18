"""Regression tests for the version 1.1 improvements: speed on edited chapters,
precise change descriptions, contents pages in front matter, the chapter
overview, heading hints and manifest path hints."""

import json
import os
import random
import time
import unittest

from publishing_checker.check import run_check
from publishing_checker.compare import describe_changes, pinpoint
from publishing_checker.report import render

from .helpers import CHAPTERS, BookTestCase, book_lines

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(REPO, "example")

WORDS = ("the a harbor lamp sea wind boat she he said looked toward light keeper night storm water "
         "grey door morning letter old ship tide gull pier town quiet slowly again never always").split()


def random_paragraphs(count, words, seed):
    rnd = random.Random(seed)
    return [" ".join(rnd.choice(WORDS) for _ in range(words)) + f" ({n})." for n in range(count)]


class EditedChapterSpeed(BookTestCase):
    """Regression: a fully copy-edited chapter took ~50 s (window frozen) or,
    above 40 paragraphs, was shown only as 'missing' plus 'added' text."""

    def check_edited_chapter(self, paragraphs, words):
        body = random_paragraphs(paragraphs, words, seed=paragraphs)
        chapters = [(CHAPTERS[0][0], body)] + CHAPTERS[1:]
        manifest = self.make_book(chapters)
        edited = [p.replace(" the ", " the very ", 1) if " the " in p else p + " Indeed." for p in body]
        lines = [CHAPTERS[0][0]] + edited + book_lines(chapters)[len(body) + 1:]
        start = time.perf_counter()
        result = self.check_txt(lines, manifest)
        elapsed = time.perf_counter() - start
        changed = [f for f in result.findings if f.kind == "Changed passage"]
        self.assertEqual(len(changed), paragraphs)
        self.assertEqual(self.kinds(result, "DIFFERENCE"), ["Changed passage"] * paragraphs)
        return elapsed

    def test_long_paragraphs_are_fast(self):
        self.assertLess(self.check_edited_chapter(40, 300), 10.0)

    def test_long_chapters_are_paired(self):
        self.assertLess(self.check_edited_chapter(150, 120), 10.0)


class ChangeDescriptions(unittest.TestCase):
    def test_word_change_without_punctuation_noise(self):
        self.assertEqual(describe_changes("he said it.", "he whispered it."), ['Changed "said" to "whispered"'])

    def test_punctuation_change_names_characters_and_place(self):
        (line,) = describe_changes("Do not sell it — not now.", "Do not sell it - not now.")
        self.assertEqual(line, 'Changed "—" [U+2014] to "-" [U+002D] after "it"')

    def test_curly_to_straight_quote_is_readable(self):
        lines = describe_changes("“Yes,” she said.", "\"Yes,\" she said.")
        self.assertEqual(lines[0], 'Changed "“" [U+201C] to \'"\' [U+0022] at the start of the paragraph')

    def test_spacing_change(self):
        self.assertEqual(describe_changes("sea,calm", "sea, calm"), ['Added (a space) after ","'])

    def test_look_alike_letter_shows_code_points(self):
        (line,) = describe_changes("the cat sat", "the cаt sat")   # Cyrillic a
        self.assertIn("U+0430", line)

    def test_many_changes_are_capped(self):
        lines = describe_changes(" ".join(f"w{i}" for i in range(20)), " ".join(f"x{i}" for i in range(20)))
        self.assertLessEqual(len(lines), 7)
        lines = describe_changes("a b c d e f g h i j k l m n o p q r",
                                 "a B c D e F g H i J k L m N o P q R")   # 9 separate changes
        self.assertEqual(len(lines), 7)
        self.assertEqual(lines[-1], "...and 3 more change(s) in this paragraph")

    def test_long_changed_region_is_shortened(self):
        expected = "Start " + "x" * 500 + " end."
        actual = "Begin " + "y" * 500 + " finish."
        exp_excerpt, act_excerpt, _ = pinpoint(expected, actual)
        self.assertLess(len(exp_excerpt), 200)
        self.assertLess(len(act_excerpt), 200)


class ContentsPage(BookTestCase):
    """A contents page listing the exact chapter titles, approved as front matter."""

    def setUp(self):
        super().setUp()
        self.front = ["THE BOOK", "Contents"] + [h for h, _ in CHAPTERS]
        self.write_paragraphs("sources/front.txt", self.front)
        self.manifest = self.make_book(extra={"front_matter_source": "sources/front.txt"})

    def test_exact_contents_page_passes(self):
        result = self.check_txt(self.front + book_lines(), self.manifest)
        self.assertPass(result)
        self.assertIn(" FM. Front matter  -  text matches", render(result))

    def test_chapter_problems_still_found_after_contents_page(self):
        lines = self.front + book_lines()
        lines[-1] = "Then she slept soundly."
        self.assertDifferences(self.check_txt(lines, self.manifest), "Changed passage")

    def test_changed_contents_page_cannot_pass(self):
        front = list(self.front)
        del front[3]                            # one contents line missing
        result = self.check_txt(front + book_lines(), self.manifest)
        self.assertIncomplete(result, "Ambiguous chapter boundary")
        self.assertIn("Whole-text difference", self.kinds(result, "DIFFERENCE"))

    def test_contents_line_in_chapter_text_is_still_ambiguous(self):
        chapters = [(CHAPTERS[0][0], CHAPTERS[0][1] + [CHAPTERS[2][0]])] + CHAPTERS[1:]
        manifest = self.make_book(chapters, extra={"front_matter_source": "sources/front.txt"})
        result = self.check_txt(self.front + book_lines(chapters), manifest)
        self.assertIncomplete(result, "Ambiguous chapter boundary")


class Overview(BookTestCase):
    def overview(self, result):
        text = render(result)
        if "CHAPTER OVERVIEW" not in text:
            return None
        return text.split("CHAPTER OVERVIEW")[1].split("\n\n")[0]

    def test_example_overview(self):
        result = run_check(os.path.join(EXAMPLE, "manifest.json"),
                           os.path.join(EXAMPLE, "assembled_with_problems.txt"))
        ov = self.overview(result)
        self.assertIn("1. Chapter 1: The Harbor  -  !! 1 difference", ov)
        self.assertIn("2. Chapter 2: The Letter [PROTECTED]  -  !! 1 difference", ov)
        self.assertIn("3. Chapter 3: The Return  -  !! 1 difference, out of order", ov)

    def test_missing_chapter_and_text_before_first_heading(self):
        lines = ["Stray line."] + book_lines(CHAPTERS[:2])
        ov = self.overview(self.check_txt(lines))
        self.assertIn("FM. Text before the first chapter heading  -  !! 1 difference", ov)
        self.assertIn("3. Chapter 3: Evening  -  !! MISSING", ov)
        self.assertIn("1. Chapter 1: Morning  -  text matches", ov)

    def test_incomplete_check_never_says_ok(self):
        manifest = self.make_book()
        path = self.path("book.docx")
        from .docx_builder import make_docx
        lines = book_lines()
        lines[1] = ('<w:p><w:r><w:t>' + lines[1] + '</w:t></w:r><w:r><w:rPr><w:vanish/></w:rPr>'
                    '<w:t> Secret.</w:t></w:r></w:p>')
        make_docx(path, lines)
        result = run_check(manifest, path)
        self.assertEqual(result.status, "ERROR")
        ov = self.overview(result)
        self.assertNotIn("  -  text matches", ov)
        self.assertIn("no differences found (check incomplete)", ov)

    def test_no_overview_without_chapter_analysis(self):
        chapters = [(CHAPTERS[0][0], CHAPTERS[0][1] + [CHAPTERS[1][0]])] + CHAPTERS[1:]
        result = self.check_txt(book_lines(chapters), self.make_book(chapters))
        self.assertIsNone(self.overview(result))
        self.assertIsNone(self.overview(run_check(self.path("nope.json"), self.path("nope.txt"))))


class HeadingHints(BookTestCase):
    def test_curly_apostrophe_heading_is_explained(self):
        chapters = [("Chapter 1: Anna's Morning", CHAPTERS[0][1])] + CHAPTERS[1:]
        manifest = self.make_book(chapters)             # manifest typed in Notepad: straight '
        lines = book_lines(chapters)
        lines[0] = "Chapter 1: Anna’s Morning"      # Word autocorrected to a curly apostrophe
        result = self.check_txt(lines, manifest)
        missing = [f for f in result.findings if f.kind == "Missing chapter"][0]
        self.assertIn("similar heading was found at manuscript paragraph 1", missing.message)
        note = [f for f in result.findings if f.kind == "Possible altered heading"][0]
        self.assertIn("U+2019", " ".join(note.details))
        self.assertIn("copy it exactly into the manifest", " ".join(note.details))


class ManifestPathHints(BookTestCase):
    def setUp(self):
        super().setUp()
        self.manifest = self.make_book()
        self.book = self.write_paragraphs("book.txt", book_lines())

    def message(self, manifest_text: str = None, raw: bytes = None):
        path = self.path("manifest.json")
        if raw is None:
            raw = manifest_text.encode("utf-8")
        with open(path, "wb") as fh:
            fh.write(raw)
        result = run_check(path, self.book)
        self.assertIncomplete(result, "Manifest problem")
        return result.findings[0]

    def test_windows_backslash_path_gets_a_hint(self):
        with open(self.manifest, encoding="utf-8") as fh:
            text = fh.read().replace("sources/ch1.txt", "sources\\ch1.txt")
        f = self.message(text)
        self.assertIn("forward slashes", f.message)
        self.assertEqual(f.source, "")   # a manifest is not an approved source

    def test_backslash_that_forms_a_control_code_gets_a_hint(self):
        with open(self.manifest, encoding="utf-8") as fh:
            data = json.load(fh)
        data["chapters"][0]["source"] = "sources\nch1.txt"   # what "sources\nch1.txt" decodes to
        f = self.message(json.dumps(data))
        self.assertIn("hidden control character", f.message)
        self.assertIn("forward slashes", f.message)

    def test_double_backslashes_work(self):
        with open(self.manifest, encoding="utf-8") as fh:
            text = fh.read().replace("sources/", "sources\\\\")
        with open(self.manifest, "w", encoding="utf-8") as fh:
            fh.write(text)
        self.assertPass(run_check(self.manifest, self.book))

    def test_utf16_manifest(self):
        with open(self.manifest, encoding="utf-8") as fh:
            text = fh.read()
        f = self.message(raw=text.encode("utf-16"))
        self.assertIn("UTF-16", f.message)
        self.assertIn("Save As", f.message)

    def test_ansi_manifest(self):
        with open(self.manifest, encoding="utf-8") as fh:
            text = fh.read().replace("Test Book", "Café Book")
        f = self.message(raw=text.encode("cp1252"))
        self.assertIn("Encoding: UTF-8", f.message)


class WindowsLaunchers(unittest.TestCase):
    """Static checks only; the launchers themselves run on Windows."""

    def test_launchers_check_for_extracted_folder(self):
        for name in ("Start Publishing Checker.bat", "Run Example Check.bat"):
            with self.subTest(name=name):
                with open(os.path.join(REPO, name), encoding="ascii") as fh:
                    text = fh.read()
                self.assertIn('if not exist "publishing_checker\\__main__.py"', text)
                self.assertIn("Extract All", text)

    def test_no_parentheses_in_echo_lines_inside_blocks(self):
        # An unescaped ")" in an echo inside an if (...) block ends the block early in cmd.exe.
        for name in ("Start Publishing Checker.bat", "Run Example Check.bat"):
            depth = 0
            with open(os.path.join(REPO, name), encoding="ascii") as fh:
                for line in fh:
                    stripped = line.strip()
                    if depth and stripped.lower().startswith("echo"):
                        self.assertNotIn(")", stripped, f"{name}: {stripped}")
                        self.assertNotIn("(", stripped, f"{name}: {stripped}")
                    elif not stripped.lower().startswith(("rem", "echo")):
                        depth += stripped.count("(") - stripped.count(")")


if __name__ == "__main__":
    unittest.main()
