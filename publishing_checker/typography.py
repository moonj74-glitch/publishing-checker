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


# Jason's rule (1.8.0): curly quotes are the house style. Where the approved text has a curly
# quotation mark and the manuscript a straight one, the finding says so. Display only.
CURLY = set("‘’“”")
STRAIGHT = set("'\"")
QUOTE_MISMATCH = ("Typography mismatch: straight quotation marks where the approved text has curly "
                  "ones. Both texts are shown exactly as written.")
_NOT_QUOTES = {k: v for k, v in _FOLD.items() if v != "'" and v != '"'}


def fold(text: str) -> str:
    """The text with quote, dash and ellipsis styles made uniform."""
    return _DASH.sub("-", _DOTS.sub("...", text.translate(_FOLD)))


def style_only(expected: str, actual: str) -> bool:
    """True when two different texts become equal once typographic style is ignored."""
    return expected != actual and fold(expected) == fold(actual)


def straight_for_curly(expected: str, actual: str) -> bool:
    """True for a style-only difference in which a curly quotation mark of the approved text
    is a straight one in the manuscript (whatever else differs in dashes or ellipses)."""
    if not style_only(expected, actual):
        return False
    # With dashes and ellipses made uniform, the texts differ only in quote characters, one for one.
    e, a = (_DASH.sub("-", _DOTS.sub("...", t.translate(_NOT_QUOTES))) for t in (expected, actual))
    return len(e) == len(a) and any(x in CURLY and y in STRAIGHT for x, y in zip(e, a))
