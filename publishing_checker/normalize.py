"""The only text normalization applied before comparison.

1. Remove soft hyphens (U+00AD), zero-width spaces (U+200B) and byte-order
   marks (U+FEFF). These are invisible layout/encoding characters.
2. Apply Unicode NFC normalization (composed and decomposed forms of the
   same accented letter compare equal).
3. Treat every run of whitespace (spaces, tabs, line breaks inside a
   paragraph, non-breaking and other Unicode spaces) as one space, and
   ignore whitespace at the start and end of a paragraph.

Nothing else is changed: letters, case, spelling, quotes, apostrophes,
dashes, hyphens, ellipses and all other punctuation are compared exactly.
"""

from __future__ import annotations

import unicodedata

_REMOVE = dict.fromkeys(map(ord, "\u00ad\u200b\ufeff"), None)


def normalize(text: str) -> str:
    text = text.translate(_REMOVE)
    text = unicodedata.normalize("NFC", text)
    return " ".join(text.split())
