"""Fixed, shared resource limits. Exceeding an input limit is never a PASS.

The limits bound memory and work against hostile files while fitting real books:
a 250,000-word manuscript with ordinary Word formatting, or a Word file with many
photos (pictures are never decompressed, only counted).
"""

from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass

MAX_FILE_BYTES = 256 * 1024 * 1024     # one .docx, pictures included
MAX_TEXT_BYTES = 8 * 1024 * 1024
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_CHARS = 4_000_000
MAX_PARAGRAPHS = 30_000
MAX_LINES = 100_000
MAX_CHAPTERS = 256
MAX_TOTAL_BYTES = 1024 * 1024 * 1024   # all inputs of one check, read one at a time
MAX_TOTAL_CHARS = 8_000_000
MAX_TOTAL_PARAGRAPHS = 60_000


class ResourceLimit(ValueError):
    pass


def bounded_read(path: str, limit: int = MAX_FILE_BYTES, *, collect: bool = True):
    """Read a regular file once, hashing exactly the bytes read; never read >limit+1.

    The initial size is only an early rejection. The read bound also covers files
    that grow after fstat. Non-regular streams/devices are refused.
    """
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as fh:
        info = os.fstat(fh.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ResourceLimit("Only regular input files are supported.")
        if info.st_size > limit:
            raise ResourceLimit(f"Input exceeds the {limit:,}-byte safety limit.")
        digest, chunks, total = hashlib.sha256(), [], 0
        while True:
            chunk = fh.read(min(1024 * 1024, limit + 1 - total))
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise ResourceLimit(f"Input exceeds the {limit:,}-byte safety limit.")
            digest.update(chunk)
            if collect:
                chunks.append(chunk)
        return b"".join(chunks), digest.hexdigest(), total


def check_paragraphs(paragraphs) -> None:
    if len(paragraphs) > MAX_PARAGRAPHS or sum(len(p.text) for p in paragraphs) > MAX_CHARS:
        raise ResourceLimit("Document exceeds the paragraph or text safety limit.")


@dataclass
class InputBudget:
    bytes: int = 0
    chars: int = 0
    paragraphs: int = 0

    def add(self, size: int, paragraphs) -> None:
        self.bytes += max(size, 0)
        self.chars += sum(len(p.text) for p in paragraphs or ())
        self.paragraphs += len(paragraphs or ())
        if (self.bytes > MAX_TOTAL_BYTES or self.chars > MAX_TOTAL_CHARS
                or self.paragraphs > MAX_TOTAL_PARAGRAPHS):
            raise ResourceLimit("The combined inputs exceed the check's safety budget.")
