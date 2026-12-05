"""Regenerate the example book (run from the repository folder).

    python tools/make_example.py

The example is a short artificial story, "The Lighthouse Keeper", in three
approved chapters, plus two assembled manuscripts:

- assembled_clean.docx matches the approved chapters (it only differs in
  layout: heading styles and a double space, which the check ignores);
- assembled_clean.epub is the same book as an e-book (one XHTML document per
  chapter), as readers would get it; it also passes;
- assembled_clean.odt is the same book saved as an OpenDocument text file
  (LibreOffice's own format); it also passes;
- assembled_with_problems.txt has exactly four planted problems, made below
  from the approved text: a duplicated paragraph, a dash changed to a hyphen
  in the protected chapter 2, a missing paragraph in chapter 3, and chapters 2
  and 3 in the wrong order.

Writes only the files in example/ (the manifest is left as it is).
"""

import os
import sys
import textwrap

sys.dont_write_bytecode = True  # keep the project folder clean
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from tests.docx_builder import make_docx, para  # noqa: E402
from tests.epub_builder import book_epub  # noqa: E402
from tests.odt_builder import book_odt  # noqa: E402

EXAMPLE = os.path.join(os.path.dirname(HERE), "example")

REFRAIN = "Keep the lamp lit, and the sea will bring them back."
LETTER = ("\"Dear Mara,\" the letter began. \"If you are reading this, the lighthouse is yours. "
          "Do not sell it — not for any price.\"")
SPRING = "By spring, the lighthouse lamp burned again."

CHAPTERS = [
    ("Chapter 1: The Harbor", [
        "The harbor woke before the town did. Gulls argued over the nets, and the tide pulled the "
        "boats gently toward the sea.",
        "Mara counted the lanterns along the pier. \"Seven lights,\" she said, \"one for every captain "
        "who came home.\"",
        "\"Eight, if you count the one nobody lights,\" said Jonah. He was coiling rope on the deck of "
        "the Marigold and did not look up. Out on the point the lighthouse stood with its windows dark, "
        "as it had stood since the storm years.",
        REFRAIN,
        "Her grandfather had carved those words above the door, long before the storm years. She read "
        "them every morning, the way other people read the weather.",
        "Ellery Vance, the harbor master, was waiting at the end of the pier with a folder under his "
        "arm. \"A man from the city has made an offer for the point,\" he said. \"A good offer, Mara. "
        "Tobias would have wanted you to have something for it.\"",
        "\"Tobias wanted the lamp lit,\" she said. But that night she left the folder open on her "
        "kitchen table and read the number twice.",
        REFRAIN,
    ]),
    ("Chapter 2: The Letter", [
        "The letter turned up in the last place she looked: under the tide tables in her "
        "grandfather's sea chest, between two almanacs that smelled of salt and pipe smoke.",
        "The envelope was yellow with age; the stamp showed a ship that no longer sailed.",
        "Inside were a single sheet and a brass key, so heavy that it tore the paper on its way out.",
        LETTER,
        "\"The lens is sound. The stairs are not. Count them as you climb: one hundred and twelve, and "
        "the fortieth is loose. A light that is kept is a promise, and the sea remembers promises "
        "longer than people do.\"",
        "It was signed with a single initial: T.",
        "Mara sat on the floor beside the chest until the window went gray. Then she put the key in "
        "her coat pocket and the folder from the city in the stove.",
    ]),
    ("Chapter 3: The Return", [
        "Jonah rowed her out at first light, because the causeway was under water and because he "
        "would not let her go alone.",
        "She counted the stairs. The fortieth was loose, exactly as promised, and the lens, when she "
        "wiped away twenty winters of salt, threw the sunrise back at her in a hundred pieces.",
        "\"It will take more than a cloth,\" Jonah said. \"It will take a winter,\" said Mara. \"Good "
        "thing I have one.\"",
        SPRING,
        "Ships that had avoided the point for twenty years began to return, one by one, as if they "
        "had only been waiting to be asked.",
        "On the first warm evening Ellery Vance walked to the end of the pier, looked at the light "
        "for a long time, and hung an eighth lantern beside the other seven.",
        REFRAIN,
    ]),
]


def write_text(path, paragraphs, wrap=False):
    blocks = [textwrap.fill(p, 72) if wrap else p for p in paragraphs]
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n\n".join(blocks) + "\n")


def problems():
    """The approved text with the four planted problems."""
    (h1, ch1), (h2, ch2), (h3, ch3) = CHAPTERS
    ch1 = ch1 + [REFRAIN]                                            # 1. a duplicated paragraph
    ch2 = [p.replace(" — ", " - ") for p in ch2]               # 2. dash -> hyphen (protected)
    assert ch2 != CHAPTERS[1][1]
    ch3 = [p for p in ch3 if p != SPRING]                            # 3. a missing paragraph
    return [(h1, ch1), (h3, ch3), (h2, ch2)]                         # 4. chapters 2 and 3 swapped


def main():
    sources = os.path.join(EXAMPLE, "sources")
    # Chapter 1 shows a plain-text file wrapped at 72 characters (single line
    # breaks inside a paragraph are wrapping); chapter 2 is unwrapped text;
    # chapter 3 is a Word file.
    write_text(os.path.join(sources, "chapter01.txt"), CHAPTERS[0][1], wrap=True)
    write_text(os.path.join(sources, "chapter02.txt"), CHAPTERS[1][1])
    make_docx(os.path.join(sources, "chapter03.docx"), CHAPTERS[2][1])
    clean = []
    for heading, body in CHAPTERS:
        clean.append(para(heading, "Heading1"))
        clean += body
    # Layout only: a double space after the first sentence (ignored by the check).
    clean[1] = clean[1].replace("did. Gulls", "did.  Gulls")
    make_docx(os.path.join(EXAMPLE, "assembled_clean.docx"), clean)
    book_epub(os.path.join(EXAMPLE, "assembled_clean.epub"), CHAPTERS)
    book_odt(os.path.join(EXAMPLE, "assembled_clean.odt"), CHAPTERS)
    write_text(os.path.join(EXAMPLE, "assembled_with_problems.txt"),
               [line for heading, body in problems() for line in [heading] + body])
    print("Example files written.")


if __name__ == "__main__":
    main()
