"""Escape untrusted values at the presentation boundary, never in compared text."""

import unicodedata

from .notes import display


def safe_text(value: str) -> str:
    """One visible line, with controls/formatting and separators spelled out.

    Includes C0/C1, ESC/OSC/CSI, DEL, bidi overrides/isolates, and Unicode
    line/paragraph separators. Ordinary international text remains readable.
    """
    value = display(value)   # note markers become plain "[footnote]" text
    return "".join(f"\\u{ord(ch):04X}" if unicodedata.category(ch) in
                   {"Cc", "Cf", "Cs", "Zl", "Zp"} else ch for ch in value)


def report_filename(stem: str) -> str:
    """A safe suggestion, not a filesystem encoding of the actual input path."""
    # Escapes from safe_text contain backslashes, which are path separators on
    # Windows. Use a fixed suggestion for unsafe or excessive basenames instead.
    if (not stem or len(stem) > 120 or stem != safe_text(stem)
            or any(ch in '<>:"/\\|?*' for ch in stem) or stem.endswith((' ', '.'))):
        return "Publishing Checker - check report.txt"
    return f"{stem} - check report.txt"
