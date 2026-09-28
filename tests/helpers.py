"""Shared helpers: build small artificial books in a temporary folder."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest

from publishing_checker.check import run_check
from publishing_checker.findings import DIFFERENCE, ERROR, NOTE

from .docx_builder import make_docx, para

CHAPTERS = [
    ("Chapter 1: Morning", [
        "Anna opened the shutters and looked at the grey water.",
        "The ferry was late again.",
        "She made tea, as she always did.",
    ]),
    ("Chapter 2: The Visitor", [
        "At noon a stranger knocked at the door.",
        "“I have come about the lighthouse,” he said.",
        "Anna did not answer at once.",
    ]),
    ("Chapter 3: Evening", [
        "The ferry came in at last, lit from stem to stern.",
        "She made tea, as she always did.",
        "Then she slept.",
    ]),
]


def book_lines(chapters=CHAPTERS, order=None) -> list[str]:
    """Paragraphs of an assembled book: heading then body for each chapter."""
    out = []
    for i in (order or range(len(chapters))):
        heading, body = chapters[i]
        out.append(heading)
        out.extend(body)
    return out


class BookTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def path(self, *parts) -> str:
        return os.path.join(self.dir, *parts)

    def write_text(self, rel: str, text: str, encoding="utf-8") -> str:
        p = self.path(rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding=encoding, newline="") as fh:
            fh.write(text)
        return p

    def write_paragraphs(self, rel: str, paragraphs: list[str]) -> str:
        return self.write_text(rel, "\n\n".join(paragraphs) + "\n")

    def write_docx(self, rel: str, blocks) -> str:
        p = self.path(rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        make_docx(p, blocks)
        return p

    def make_book(self, chapters=CHAPTERS, protected=(2,), include_heading=False, fmt="txt",
                  extra: dict | None = None) -> str:
        """Write approved sources and a manifest; return the manifest path."""
        entries = []
        for n, (heading, body) in enumerate(chapters, start=1):
            rel = f"sources/ch{n}.{fmt}"
            paragraphs = ([heading] if include_heading else []) + body
            if fmt == "txt":
                self.write_paragraphs(rel, paragraphs)
            else:
                self.write_docx(rel, paragraphs)
            entries.append({"heading": heading, "source": rel, "protected": n in protected})
        data = {"manifest_version": 1, "title": "Test Book", "sources_include_heading": include_heading,
                "chapters": entries}
        data.update(extra or {})
        return self.write_manifest(data)

    def write_manifest(self, data) -> str:
        return self.write_text("manifest.json", json.dumps(data, indent=2, ensure_ascii=False))

    def check_txt(self, paragraphs, manifest=None, name="book.txt"):
        manifest = manifest or self.make_book()
        return run_check(manifest, self.write_paragraphs(name, paragraphs))

    # -- assertions -------------------------------------------------------
    def kinds(self, result, severity=None):
        return [f.kind for f in result.findings if severity is None or f.severity == severity]

    def assertPass(self, result):
        problems = [f"{f.severity}: {f.kind}: {f.message}" for f in result.findings if f.severity != NOTE]
        self.assertEqual(result.status, "PASS", "\n".join(problems))
        self.assertEqual(result.exit_code, 0)

    def assertDifferences(self, result, *kinds):
        self.assertEqual(result.status, "DIFFERENCES",
                         [f"{f.severity}: {f.kind}: {f.message}" for f in result.findings])
        self.assertEqual(result.exit_code, 1)
        found = self.kinds(result, DIFFERENCE)
        for k in kinds:
            self.assertIn(k, found)

    def assertIncomplete(self, result, *kinds):
        self.assertEqual(result.status, "ERROR", [f"{f.severity}: {f.kind}" for f in result.findings])
        self.assertEqual(result.exit_code, 2)
        found = self.kinds(result, ERROR)
        for k in kinds:
            self.assertIn(k, found)


def tree_snapshot(folder: str) -> dict[str, str]:
    """Map every file under folder to its SHA-256, to prove nothing changed."""
    snap = {}
    for base, _dirs, files in os.walk(folder):
        for f in files:
            p = os.path.join(base, f)
            with open(p, "rb") as fh:
                snap[os.path.relpath(p, folder)] = hashlib.sha256(fh.read()).hexdigest()
    return snap


__all__ = ["BookTestCase", "CHAPTERS", "book_lines", "para", "tree_snapshot"]
