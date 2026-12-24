"""Missing, invalid and inconsistent inputs give ERROR (exit 2), never PASS."""

import json

from publishing_checker.check import run_check
from publishing_checker.findings import DIFFERENCE, NOTE

from .helpers import CHAPTERS, BookTestCase, book_lines


def base_manifest(**changes):
    data = {"manifest_version": 1, "sources_include_heading": False,
            "chapters": [{"heading": h, "source": f"sources/ch{n}.txt"} for n, (h, _) in enumerate(CHAPTERS, 1)]}
    data.update(changes)
    return data


class ManifestProblems(BookTestCase):
    def setUp(self):
        super().setUp()
        self.make_book()  # writes the sources
        self.book = self.write_paragraphs("book.txt", book_lines())

    def check_manifest(self, data):
        text = data if isinstance(data, str) else json.dumps(data)
        return run_check(self.write_text("manifest.json", text), self.book)

    def test_missing_manifest(self):
        self.assertIncomplete(run_check(self.path("nope.json"), self.book), "Manifest problem")

    def test_invalid_json(self):
        result = self.check_manifest('{"manifest_version": 1,')
        self.assertIncomplete(result, "Manifest problem")
        self.assertIn("line 1", result.findings[0].message)

    def test_unknown_key_is_rejected(self):
        # A typo such as "protect" must not silently leave a chapter unprotected.
        data = base_manifest()
        data["chapters"][1]["protect"] = True
        self.assertIncomplete(self.check_manifest(data), "Manifest problem")

    def test_required_heading_setting(self):
        data = base_manifest()
        del data["sources_include_heading"]
        self.assertIncomplete(self.check_manifest(data), "Manifest problem")

    def test_bad_values(self):
        cases = {
            "version": base_manifest(manifest_version=2),
            "version true": base_manifest(manifest_version=True),
            "version 1.0": base_manifest(manifest_version=1.0),
            "no chapters": base_manifest(chapters=[]),
            "breaks": base_manifest(txt_paragraph_breaks="sometimes"),
            "not object": [],
        }
        for name, data in cases.items():
            with self.subTest(name):
                self.assertIncomplete(self.check_manifest(data), "Manifest problem")

    def test_bad_chapter_entries(self):
        for name, change in {
            "empty heading": {"heading": "  "},
            "absolute path": {"source": "/etc/ch1.txt"},
            "windows absolute": {"source": "C:\\book\\ch1.txt"},
            "protected not bool": {"protected": "yes"},
        }.items():
            with self.subTest(name):
                data = base_manifest()
                data["chapters"][0].update(change)
                self.assertIncomplete(self.check_manifest(data), "Manifest problem")

    def test_duplicate_heading_and_source(self):
        data = base_manifest()
        data["chapters"][2]["heading"] = data["chapters"][0]["heading"]
        self.assertIncomplete(self.check_manifest(data), "Manifest problem")
        data = base_manifest()
        data["chapters"][2]["source"] = "sources/../sources/ch1.txt"
        self.assertIncomplete(self.check_manifest(data), "Manifest problem")

    def test_duplicate_json_keys_are_rejected(self):
        # Regression: json.loads would silently keep only the last value.
        text = json.dumps(base_manifest()).replace(
            '"sources/ch2.txt"}', '"sources/ch2.txt", "protected": true, "protected": false}')
        self.assertIn('"protected": false', text)
        self.assertIncomplete(self.check_manifest(text), "Manifest problem")

    def test_backslash_paths_are_accepted(self):
        data = base_manifest()
        for ch in data["chapters"]:
            ch["source"] = ch["source"].replace("/", "\\")
        self.assertPass(self.check_manifest(data))


class FileProblems(BookTestCase):
    def test_missing_source_file(self):
        manifest = self.make_book()
        import os
        os.remove(self.path("sources", "ch2.txt"))
        result = self.check_txt(book_lines(), manifest)
        self.assertIncomplete(result, "Unreadable input", "Check not completed")
        self.assertIn("sources/ch2.txt", result.findings[0].message)

    def test_missing_manuscript(self):
        self.assertIncomplete(run_check(self.make_book(), self.path("missing.txt")), "Unreadable input")

    def test_manuscript_is_a_folder(self):
        self.assertIncomplete(run_check(self.make_book(), self.dir), "Unreadable input")

    def test_non_utf8_source(self):
        manifest = self.make_book()
        with open(self.path("sources", "ch1.txt"), "wb") as fh:
            fh.write("Caf\u00e9 cr\u00e8me".encode("latin-1"))
        self.assertIncomplete(self.check_txt(book_lines(), manifest), "Unreadable input")

    def test_utf16_manuscript(self):
        manifest = self.make_book()
        path = self.write_text("book.txt", "\n\n".join(book_lines()), encoding="utf-16")
        self.assertIncomplete(run_check(manifest, path), "Unreadable input")

    def test_unsupported_extensions(self):
        manifest = self.make_book()
        for ext in (".doc", ".pdf", ".md", ""):
            with self.subTest(ext=ext):
                path = self.write_text("book" + ext, "\n\n".join(book_lines()))
                result = run_check(manifest, path)
                self.assertIncomplete(result, "Unreadable input")

    def test_empty_manuscript(self):
        manifest = self.make_book()
        path = self.write_text("book.txt", "\n \n\t\n")
        self.assertIncomplete(run_check(manifest, path), "Unreadable input")

    def test_manuscript_is_one_of_the_sources(self):
        manifest = self.make_book()
        self.assertIncomplete(run_check(manifest, self.path("sources", "ch1.txt")), "Invalid input")
        self.assertIncomplete(run_check(manifest, manifest), "Invalid input")

    def test_heading_setting_mismatch(self):
        manifest = self.make_book(include_heading=True)
        self.write_paragraphs("sources/ch2.txt", CHAPTERS[1][1])  # heading missing from one source
        self.assertIncomplete(self.check_txt(book_lines(), manifest), "Source heading mismatch")
        manifest = self.make_book(include_heading=False)
        self.write_paragraphs("sources/ch2.txt", [CHAPTERS[1][0]] + CHAPTERS[1][1])
        self.assertIncomplete(self.check_txt(book_lines(), manifest), "Source heading mismatch")

    def test_source_with_only_heading(self):
        manifest = self.make_book(include_heading=True)
        self.write_paragraphs("sources/ch3.txt", [CHAPTERS[2][0]])
        self.assertIncomplete(self.check_txt(book_lines(), manifest), "Empty chapter source")


class AmbiguousBoundaries(BookTestCase):
    def ambiguous_book(self):
        # Chapter 1's approved text contains a paragraph identical to chapter 2's heading.
        chapters = [(CHAPTERS[0][0], CHAPTERS[0][1] + [CHAPTERS[1][0]])] + CHAPTERS[1:]
        return chapters, self.make_book(chapters)

    def test_identical_text_is_still_not_a_pass(self):
        chapters, manifest = self.ambiguous_book()
        result = self.check_txt(book_lines(chapters), manifest)
        self.assertIncomplete(result, "Ambiguous chapter boundary")
        self.assertIn("Whole-text comparison", self.kinds(result, NOTE))

    def test_differences_are_still_shown(self):
        chapters, manifest = self.ambiguous_book()
        lines = book_lines(chapters)
        lines[-1] = "Then she slept soundly."
        result = self.check_txt(lines, manifest)
        self.assertIncomplete(result, "Ambiguous chapter boundary")
        self.assertIn("Whole-text difference", self.kinds(result, DIFFERENCE))
