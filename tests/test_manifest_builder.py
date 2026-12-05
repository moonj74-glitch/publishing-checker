"""Making and editing manifests without writing JSON (manifest_builder.py),
and saving them through the protected save path."""

import json
import os
from unittest import mock

from publishing_checker import manifest_builder as mb
from publishing_checker.check import PASS, run_check
from publishing_checker.manifest import load_manifest
from publishing_checker.saving import ReportSaveError, save_report

from .helpers import CHAPTERS, BookTestCase, book_lines, tree_snapshot


class ManifestBuilder(BookTestCase):
    def sources(self, include_heading=False):
        self.make_book()                  # writes sources/ch1..3.txt (and a manifest we ignore)
        return [self.path("sources", f"ch{n}.txt") for n in range(1, len(CHAPTERS) + 1)]

    def draft(self):
        paths = self.sources()
        return mb.Draft(title="The Lighthouse", chapters=[
            mb.ChapterDraft(p, heading, protected=(n == 2))
            for n, (p, (heading, _body)) in enumerate(zip(paths, CHAPTERS), start=1)])

    def test_draft_becomes_a_valid_manifest_that_checks_the_book(self):
        draft = self.draft()
        target = self.path("made.json")
        self.assertEqual(mb.problems(draft, target), [])
        text = mb.to_json(draft, target)
        data = json.loads(text)
        self.assertEqual(data["manifest_version"], 1)
        self.assertEqual([c["source"] for c in data["chapters"]],
                         ["sources/ch1.txt", "sources/ch2.txt", "sources/ch3.txt"])
        self.assertEqual([c["protected"] for c in data["chapters"]], [False, True, False])
        self.write_text("made.json", text)
        manifest, findings = load_manifest(target)
        self.assertIsNotNone(manifest, findings)
        book = self.write_paragraphs("book.txt", book_lines())
        self.assertEqual(run_check(target, book).status, PASS)

    def test_paths_are_relative_with_forward_slashes(self):
        draft = self.draft()
        os.makedirs(self.path("Manifests – été"))
        data = json.loads(mb.to_json(draft, self.path("Manifests – été", "book manifest.json")))
        self.assertEqual(data["chapters"][0]["source"], "../sources/ch1.txt")

    def test_problems_are_explained_in_plain_words(self):
        self.assertIn("Add at least one chapter file.", mb.problems(mb.Draft(), None))
        draft = self.draft()
        draft.chapters[1].heading = "  "
        draft.chapters[2].heading = CHAPTERS[0][0].replace(" ", "  ")      # same after normalization
        draft.chapters.append(mb.ChapterDraft(draft.chapters[0].source, "Chapter 9"))
        draft.chapters.append(mb.ChapterDraft(self.path("sources", "gone.txt"), "Chapter 10"))
        draft.chapters.append(mb.ChapterDraft(self.write_text("notes.pdf", "x"), "Chapter 11"))
        found = "\n".join(mb.problems(draft, self.path("m.json")))
        self.assertIn("Chapter 2 has no heading", found)
        self.assertIn("Chapters 1 and 3 have the same heading", found)
        self.assertIn("The same file is used twice (chapter 1 and chapter 4)", found)
        self.assertIn("no longer exists", found)
        self.assertIn("must be .docx, .odt, .txt or .epub: notes.pdf", found)
        with self.assertRaises(ValueError):
            mb.to_json(draft, self.path("m.json"))

    def test_chapter_limit_and_other_drive(self):
        draft = self.draft()
        with mock.patch.object(mb, "MAX_CHAPTERS", 2):
            self.assertIn("at most 2 chapters", "\n".join(mb.problems(draft, None)))
        with mock.patch.object(mb.os.path, "relpath", side_effect=ValueError("different drive")):
            self.assertIn("different drive", "\n".join(mb.problems(draft, self.path("m.json"))))

    def test_existing_manifest_round_trip(self):
        manifest = self.make_book()
        self.write_text("front.txt", "Title page\n\nFor Anna.")
        with open(manifest, encoding="utf-8") as fh:
            data = json.load(fh)
        data.update(title="Round trip", front_matter_source="front.txt", txt_paragraph_breaks="each_line")
        self.write_text("manifest.json", json.dumps(data))
        draft, reasons = mb.load_draft(manifest)
        self.assertEqual(reasons, [])
        self.assertEqual(draft.title, "Round trip")
        self.assertEqual(draft.front_matter, self.path("front.txt"))
        self.assertEqual(draft.txt_paragraph_breaks, "each_line")
        self.assertEqual([c.protected for c in draft.chapters], [c.get("protected", False) for c in data["chapters"]])
        again = json.loads(mb.to_json(draft, manifest))
        self.assertEqual(again["front_matter_source"], "front.txt")
        self.assertEqual(again["txt_paragraph_breaks"], "each_line")
        self.assertEqual([c["heading"] for c in again["chapters"]], [c["heading"] for c in data["chapters"]])

    def test_unreadable_manifest_cannot_be_edited(self):
        bad = self.write_text("bad.json", "{not json")
        draft, reasons = mb.load_draft(bad)
        self.assertIsNone(draft)
        self.assertTrue(reasons)

    def test_suggested_headings_from_the_manuscript(self):
        paths = self.sources()
        draft = mb.Draft(chapters=[mb.ChapterDraft(p) for p in paths])
        draft.chapters[0].heading = "Typed by hand"
        book = self.write_paragraphs("book.txt", book_lines())
        found = mb.suggest_headings(draft, book)
        self.assertNotIn(0, found)                                   # typed headings are kept
        self.assertEqual(found[1], (CHAPTERS[1][0], mb.FROM_MANUSCRIPT))
        self.assertEqual(found[2], (CHAPTERS[2][0], mb.FROM_MANUSCRIPT))
        self.assertEqual(mb.suggest_headings(draft, ""), {})          # nothing to suggest from
        self.assertEqual(mb.suggest_headings(draft, self.path("missing.txt")), {})

    def test_suggested_headings_from_the_first_line_of_each_file(self):
        paths = []
        for n, (heading, body) in enumerate(CHAPTERS, start=1):
            paths.append(self.write_paragraphs(f"with heading {n}.txt", [heading] + body))
        draft = mb.Draft(sources_include_heading=True, chapters=[mb.ChapterDraft(p) for p in paths])
        found = mb.suggest_headings(draft)
        self.assertEqual([found[i][0] for i in range(len(CHAPTERS))], [h for h, _ in CHAPTERS])
        self.assertEqual({origin for _h, origin in found.values()}, {mb.FROM_FILE})

    def test_saving_a_manifest_never_replaces_a_chapter_file(self):
        draft = self.draft()
        protected = draft.input_paths()
        before = tree_snapshot(self.dir)
        for target in (draft.chapters[0].source, self.path("manifest.txt")):
            with self.subTest(target=target), self.assertRaises(ReportSaveError):
                save_report(mb.to_json(draft, self.path("x.json")), target, protected,
                            overwrite=True, extension=".json")
        self.assertEqual(tree_snapshot(self.dir), before)
        written = save_report(mb.to_json(draft, self.path("new.json")), self.path("new.json"), protected,
                              extension=".json")
        self.assertIsNotNone(load_manifest(written)[0])
