"""Real books must fit inside the safety limits.

Word splits each paragraph into several formatted runs, so a long manuscript
has far more XML elements than paragraphs. Version 1.3.2's first limits
(200,000 XML elements, 32 MiB per .docx) refused an ordinary 120,000-word
book with direct formatting, and any Word file with a few dozen photos.
Hostile files are still refused: see test_security.py, which lowers each
limit to show it is enforced.
"""

import json
import os
import random
import zipfile

from publishing_checker import docx_limits
from publishing_checker.check import PASS, run_check

from .docx_builder import make_docx
from .helpers import BookTestCase

RPR = ('<w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman"/>'
       '<w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr>')
PPR = '<w:pPr><w:spacing w:after="0" w:line="480" w:lineRule="auto"/><w:ind w:firstLine="720"/></w:pPr>'


def word_paragraph(text, runs):
    """A paragraph as Word saves one after editing: direct formatting, split runs."""
    words = text.split()
    size = max(1, len(words) // runs)
    chunks = [" ".join(words[i:i + size]) for i in range(0, len(words), size)]
    body = "".join(f'<w:r w:rsidR="00A1B2C3">{RPR}<w:t xml:space="preserve">{c} </w:t></w:r>' for c in chunks)
    return f'<w:p w:rsidR="00A1B2C3" w:rsidRDefault="00D4E5F6">{PPR}{body}</w:p>'


class RealBookSizes(BookTestCase):
    def book(self, words_total, runs, extra_parts=None):
        rnd = random.Random(7)
        vocab = ["".join(rnd.choice("abcdefghijklmnoprstuvwy") for _ in range(rnd.randint(2, 9)))
                 for _ in range(5000)]
        paragraphs, left = [], words_total
        while left > 0:
            n = rnd.randint(5, 50)
            left -= n
            paragraphs.append(" ".join(rnd.choice(vocab) for _ in range(n)) + ".")
        os.makedirs(self.path("sources"), exist_ok=True)
        self.write_text("sources/ch1.txt", "\n\n".join(paragraphs))
        self.write_text("manifest.json", json.dumps({
            "manifest_version": 1, "sources_include_heading": False,
            "chapters": [{"heading": "Chapter 1", "source": "sources/ch1.txt"}]}))
        path = self.path("book.docx")
        make_docx(path, ["<w:p><w:r><w:t>Chapter 1</w:t></w:r></w:p>"]
                  + [word_paragraph(p, runs) for p in paragraphs], extra_parts=extra_parts)
        return self.path("manifest.json"), path

    def test_long_formatted_book_passes(self):
        manifest, book = self.book(120_000, 6)
        with zipfile.ZipFile(book) as zf:
            elements = zf.read("word/document.xml").count(b"<w:")
        self.assertGreater(elements, 200_000)                # over the first 1.3.2 limit
        self.assertLess(elements, docx_limits.MAX_XML_NODES // 4)
        result = run_check(manifest, book)
        self.assertEqual(result.status, PASS, [f.message for f in result.findings])

    def test_word_file_with_many_photos_passes(self):
        # 40 MiB of incompressible picture data (stored, as JPEG usually is),
        # not referenced from the text: it is never decompressed or read.
        photos = {f"word/media/image{n}.jpeg": os.urandom(4 * 1024 * 1024) for n in range(10)}
        manifest, book = self.book(2_000, 2)
        with zipfile.ZipFile(book, "a", zipfile.ZIP_STORED) as zf:
            for name, data in photos.items():
                zf.writestr(name, data)
        self.assertGreater(os.path.getsize(book), 40 * 1024 * 1024)
        result = run_check(manifest, book)
        self.assertEqual(result.status, PASS, [f.message for f in result.findings])

    def test_limit_message_names_the_file_and_says_what_happened(self):
        manifest, book = self.book(3_000, 4)
        from unittest import mock
        with mock.patch.object(docx_limits, "MAX_XML_NODES", 500):
            result = run_check(manifest, book)
        self.assertIncomplete(result, "Unreadable input")
        message = [f.message for f in result.findings if f.kind == "Unreadable input"][0]
        self.assertIn("book.docx", message)
        self.assertIn("safety limits", message)
        self.assertIn("not checked", message)
