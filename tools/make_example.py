"""Regenerate the example .docx files (run from the repository folder).

    python tools/make_example.py

Writes only example/sources/chapter03.docx and example/assembled_clean.docx.
"""

import os
import sys

sys.dont_write_bytecode = True  # keep the project folder clean
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from tests.docx_builder import make_docx, para  # noqa: E402

EXAMPLE = os.path.join(os.path.dirname(HERE), "example")

CHAPTER3 = [
    "By spring, the lighthouse lamp burned again.",
    "Ships that had avoided the point for twenty years began to return, one by one, "
    "as if they had only been waiting to be asked.",
    "Keep the lamp lit, and the sea will bring them back.",
]

make_docx(os.path.join(EXAMPLE, "sources", "chapter03.docx"), CHAPTER3)

make_docx(os.path.join(EXAMPLE, "assembled_clean.docx"), [
    para("Chapter 1: The Harbor", "Heading1"),
    # Same words as the source; the line breaks and double spaces are layout only.
    "The harbor woke before the town did.  Gulls argued over the nets, and the tide pulled the boats "
    "gently toward the sea.",
    "Mara counted the lanterns along the pier. \"Seven lights,\" she said, \"one for every captain who came home.\"",
    "Keep the lamp lit, and the sea will bring them back.",
    "Her grandfather had carved those words above the door, long before the storm years. She read them "
    "every morning, the way other people read the weather.",
    "Keep the lamp lit, and the sea will bring them back.",
    para("Chapter 2: The Letter", "Heading1"),
    "The envelope was yellow with age; the stamp showed a ship that no longer sailed.",
    "\"Dear Mara,\" the letter began. \"If you are reading this, the lighthouse is yours. "
    "Do not sell it — not for any price.\"",
    "It was signed with a single initial: T.",
    para("Chapter 3: The Return", "Heading1"),
    *CHAPTER3,
])
print("Example .docx files written.")
