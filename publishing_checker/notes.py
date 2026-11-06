"""How native Word footnotes and endnotes appear in the compared text.

A note reference becomes the marker "[footnote]" (or "[endnote]") at its
place in the paragraph, and the note's own text becomes paragraphs that
follow the paragraph referring to it: "[footnote text] ..." and, for further
paragraphs of the same note, "[footnote text, continued] ...". Note numbers
are not compared: Word numbers notes automatically, and a chapter's notes
are often renumbered when chapters are joined.

Every marker is wrapped in U+200B (zero-width space). normalize() removes
that character from all input text, so no typed text can imitate a note:
a real note and the words "[footnote]" typed in a file never compare equal.
The wrapping is invisible in reports (display() turns markers into plain
brackets); it exists only in the compared text.
"""

from __future__ import annotations

import re

KINDS = ("footnote", "endnote")
_MARK = "\u200b"


def reference(kind: str) -> str:
    return f"{_MARK}[{kind}]{_MARK}"


def prefix(kind: str, continued: bool = False) -> str:
    return f"{_MARK}[{kind} text{', continued' if continued else ''}]{_MARK} "


_DISPLAY = re.compile("\u200b\\[((?:footnote|endnote)(?: text(?:, continued)?)?)\\]\u200b")
# What is left of a marker when an excerpt cuts through it ("...note text]" + mark).
_PARTIAL = re.compile("(?<=\\])\u200b|\u200b(?=\\[)")


_REFERENCE = re.compile("\u200b\\[(?:footnote|endnote)\\]\u200b")


def plain(text: str) -> str:
    """The text without its note reference markers (used only to recognise a
    heading that carries a note; the marked text is what gets compared)."""
    return " ".join(_REFERENCE.sub("", text).split()) if _MARK in text else text


def display(text: str) -> str:
    """Note markers as readers of a report should see them (display only)."""
    if _MARK not in text:
        return text
    return _PARTIAL.sub("", _DISPLAY.sub(r"[\1]", text))
