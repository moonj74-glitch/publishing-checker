"""Escape untrusted values at the presentation boundary, never in compared text."""

import unicodedata


def safe_text(value: str) -> str:
    """One visible line, with controls/formatting and separators spelled out.

    Includes C0/C1, ESC/OSC/CSI, DEL, bidi overrides/isolates, and Unicode
    line/paragraph separators. Ordinary international text remains readable.
    """
    return "".join(f"\\u{ord(ch):04X}" if unicodedata.category(ch) in
                   {"Cc", "Cf", "Cs", "Zl", "Zp"} else ch for ch in value)
