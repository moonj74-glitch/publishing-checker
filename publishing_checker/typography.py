"""Recognise differences that are only typographic style (display only).

A typesetting program, Word's AutoFormat or an e-book tool often turns
straight quotes into curly ones, "--" into a dash or "..." into an ellipsis.
Those are still differences: the checker compares punctuation exactly
(README section 5) and never treats them as equal. This module only lets the
report say that a changed paragraph has the same words and differs in quote
marks, apostrophes, dashes or ellipses alone, so such changes can be told
apart from real edits. It never decides PASS.
"""

from __future__ import annotations

import re

_FOLD = str.maketrans({
    **dict.fromkeys(map(ord, "‘’‚‛′`´"), "'"),
    **dict.fromkeys(map(ord, "“”„‟″"), '"'),
    **dict.fromkeys(map(ord, "‐‑‒–—―−"), "-"),
    0x2026: "...",
})
_DASH = re.compile(r" ?-+ ?")
_DOTS = re.compile(r"\. \. \.")

STYLE_ONLY = ("Same words; only quote marks, apostrophes, dashes or ellipses differ "
              "(for example straight and curly quotes). Still a difference: punctuation is "
              "compared exactly.")


def fold(text: str) -> str:
    """The text with quote, dash and ellipsis styles made uniform."""
    return _DASH.sub("-", _DOTS.sub("...", text.translate(_FOLD)))


def style_only(expected: str, actual: str) -> bool:
    """True when two different texts become equal once typographic style is ignored."""
    return expected != actual and fold(expected) == fold(actual)
