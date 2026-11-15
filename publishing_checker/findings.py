"""Finding records shared by the readers, the comparison and the report."""

from __future__ import annotations

from dataclasses import dataclass, field

ERROR = "ERROR"            # the check could not be completed reliably
DIFFERENCE = "DIFFERENCE"  # the manuscript does not match the approved text
NOTE = "NOTE"              # information only; never changes the result


@dataclass
class Finding:
    severity: str
    kind: str
    message: str
    chapter: str = ""
    protected: bool = False
    source: str = ""        # approved source file and location
    manuscript: str = ""    # location in the assembled manuscript
    expected: str = ""      # excerpt of approved text
    actual: str = ""        # excerpt of manuscript text
    details: list[str] = field(default_factory=list)
    # Manifest positions this finding concerns (0 = front matter); used for the
    # per-chapter overview in the report.
    chapter_numbers: list[int] = field(default_factory=list)
    # A changed paragraph whose words are the same and whose quote marks,
    # apostrophes, dashes or ellipses differ (typography.py). Display only.
    style_only: bool = False


@dataclass(frozen=True)
class Paragraph:
    """One non-blank paragraph after normalization."""

    text: str       # normalized text used for comparison
    location: str   # human-readable location inside its file
