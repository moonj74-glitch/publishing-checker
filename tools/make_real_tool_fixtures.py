"""Write the real-tool test files in tests/fixtures/real_tools/ (developer tool).

The checker's other tests build Word and EPUB files by hand, imitating the
markup of real programs. These files are made by real programs instead:
pandoc, LibreOffice and Calibre, from the artificial example story in example/sources.
They are committed, so the tests need neither program; this script is only for
regenerating them. It needs `pandoc`, LibreOffice (`soffice`) and Calibre (`ebook-convert`) on the PATH,
writes only into tests/fixtures/real_tools/ and a temporary folder, and never
changes example/.

    python3 -B tools/make_real_tool_fixtures.py
    python3 -B tools/make_real_tool_fixtures.py --odt   # only the OpenDocument files (1.8.0);
                                                         # needs pandoc and LibreOffice, not Calibre
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from publishing_checker import readers  # noqa: E402

EXAMPLE = os.path.join(ROOT, "example")
OUT = os.path.join(ROOT, "tests", "fixtures", "real_tools")
TITLE = "The Lighthouse Keeper"


def book_markdown() -> str:
    with open(os.path.join(EXAMPLE, "manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    parts = []
    for ch in manifest["chapters"]:
        read = readers.read_document(os.path.join(EXAMPLE, ch["source"]), ch["source"])
        if read.paragraphs is None:
            raise SystemExit(f"Could not read {ch['source']}")
        parts.append("# " + ch["heading"])
        parts += [p.text for p in read.paragraphs]
    return "\n\n".join(parts) + "\n"


FOOTNOTES = {  # (chapter index, paragraph index): artificial note text
    (0, 2): "The Marigold was built in the harbor yard the year the lighthouse went dark.",
    (2, 1): "Ellery Vance kept the harbor ledger for thirty-one years.",
}


def footnote_set(tmp: str, office: tuple) -> list[str]:
    """Approved chapters as pandoc Word files with real footnotes, the whole book
    re-saved by LibreOffice, and a manifest: the check should PASS."""
    with open(os.path.join(EXAMPLE, "manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    work = os.path.join(tmp, "notes")
    os.makedirs(work)
    book, chapters = [], []
    for c, ch in enumerate(manifest["chapters"]):
        read = readers.read_document(os.path.join(EXAMPLE, ch["source"]), ch["source"])
        paras, notes = [], []
        for p, para in enumerate(read.paragraphs):
            if (c, p) in FOOTNOTES:
                paras.append(f"{para.text}[^n{c}{p}]")
                notes.append(f"[^n{c}{p}]: {FOOTNOTES[(c, p)]}")
            else:
                paras.append(para.text)
        name = f"chapter{c + 1:02}.docx"
        with open(os.path.join(work, f"chapter{c + 1:02}.md"), "w", encoding="utf-8") as f:
            f.write("\n\n".join(paras + notes) + "\n")
        run("pandoc", "-f", "markdown-smart", f"chapter{c + 1:02}.md", "-o", name, cwd=work)
        book += ["# " + ch["heading"]] + paras + notes
        chapters.append({"heading": ch["heading"], "source": f"footnotes/{name}",
                         "protected": ch["protected"]})
    with open(os.path.join(work, "book.md"), "w", encoding="utf-8") as f:
        f.write("\n\n".join(book) + "\n")
    run("pandoc", "-f", "markdown-smart", "book.md", "-o", "book.docx", cwd=work)
    run(*office, "odt", "book.docx", cwd=work)
    run(*office, "docx:MS Word 2007 XML", "--outdir", "lo", "book.odt", cwd=work)
    target = os.path.join(OUT, "footnotes")
    os.makedirs(target, exist_ok=True)
    for c in range(len(chapters)):
        name = f"chapter{c + 1:02}.docx"
        shutil.copyfile(os.path.join(work, name), os.path.join(target, name))
    shutil.copyfile(os.path.join(work, "lo", "book.docx"), os.path.join(OUT, "libreoffice-footnotes.docx"))
    with open(os.path.join(OUT, "footnotes-manifest.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"manifest_version": 1, "title": "The Lighthouse Keeper with footnotes (artificial)",
                   "sources_include_heading": False, "chapters": chapters}, f, indent=2)
        f.write("\n")
    return [f"footnotes/chapter{c + 1:02}.docx" for c in range(len(chapters))] + [
        "libreoffice-footnotes.docx", "footnotes-manifest.json"]


FEATURES = """# Chapter One

A plain paragraph with *italic* and **bold** words and a [link](https://example.com).

1. First numbered item
2. Second numbered item

- A bullet

![A lighthouse at night](picture.png)

| Name | Role |
|------|------|
| Mara | Keeper |

> A quoted block of text.

Text with a footnote.[^1]

[^1]: The note text.
"""


def tiny_png() -> bytes:
    """An 8 x 8 orange square (standard library only)."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\x00" + b"\xe0\x80\x20" * 8 for _ in range(8))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def feature_set(tmp: str, office: tuple) -> list[str]:
    """One chapter with a numbered list, a bullet, a picture, a table, a block
    quotation and a footnote, as pandoc and LibreOffice write them."""
    work = os.path.join(tmp, "features")
    os.makedirs(work)
    with open(os.path.join(work, "features.md"), "w", encoding="utf-8") as f:
        f.write(FEATURES)
    with open(os.path.join(work, "picture.png"), "wb") as f:
        f.write(tiny_png())
    run("pandoc", "-f", "markdown-smart", "features.md", "-o", "features-pandoc.docx", cwd=work)
    run("pandoc", "-f", "markdown-smart", "features.md", "-t", "epub3", "--metadata", "title=Features",
        "--epub-title-page=false", "-o", "features-pandoc.epub", cwd=work)
    run(*office, "odt", "features-pandoc.docx", cwd=work)
    os.replace(os.path.join(work, "features-pandoc.odt"), os.path.join(work, "features-libreoffice.odt"))
    run(*office, "docx:MS Word 2007 XML", "features-libreoffice.odt", cwd=work)
    run(*office, "epub", "features-libreoffice.odt", cwd=work)
    names = ["features-pandoc.docx", "features-pandoc.epub", "features-libreoffice.docx",
             "features-libreoffice.epub"]
    for name in names:
        shutil.copyfile(os.path.join(work, name), os.path.join(OUT, name))
    return names


ODF = ('<?xml version="1.0" encoding="UTF-8"?>\n<office:document '
       'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
       'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
       'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
       'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
       'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
       'xmlns:dc="http://purl.org/dc/elements/1.1/" office:version="1.3" '
       'office:mimetype="application/vnd.oasis.opendocument.text">'
       '{styles}<office:body><office:text>{changes}'
       '<text:p>Chapter One</text:p><text:p>An ordinary paragraph.</text:p>{body}'
       '</office:text></office:body></office:document>\n')
CHANGE = ('<text:tracked-changes><text:changed-region text:id="c1"><text:{kind}><office:change-info>'
          '<dc:creator>Editor</dc:creator><dc:date>2026-01-01T00:00:00</dc:date></office:change-info>'
          '{deleted}</text:{kind}></text:changed-region></text:tracked-changes>')
HIDDEN = ('<office:automatic-styles><style:style style:name="H" style:family="{family}">'
          '<style:text-properties text:display="none"/></style:style></office:automatic-styles>')
# Word features that must not pass silently, written by LibreOffice in its own Word markup.
RISKS = {
    "tracked-insertion": ("", CHANGE.format(kind="insertion", deleted=""),
                          '<text:p>Before <text:change-start text:change-id="c1"/>inserted words'
                          '<text:change-end text:change-id="c1"/> after.</text:p>'),
    "tracked-deletion": ("", CHANGE.format(kind="deletion", deleted="<text:p>removed words</text:p>"),
                         '<text:p>Before <text:change text:change-id="c1"/> after.</text:p>'),
    "hidden-words": (HIDDEN.format(family="text"), "",
                     '<text:p>Visible <text:span text:style-name="H">secret words</text:span> text.</text:p>'),
    "hidden-paragraph": (HIDDEN.format(family="paragraph"), "",
                         '<text:p text:style-name="H">A hidden paragraph.</text:p>'),
    "text-box": ("", "", '<text:p>Anchor <draw:frame text:anchor-type="as-char" svg:width="5cm" '
                         'svg:height="2cm"><draw:text-box><text:p>Boxed words</text:p></draw:text-box>'
                         '</draw:frame> text.</text:p>'),
    "comment": ("", "", '<text:p>Commented<office:annotation><dc:creator>Editor</dc:creator>'
                        '<text:p>A comment.</text:p></office:annotation> text.</text:p>'),
    "header": ('<office:automatic-styles><style:page-layout style:name="pm1"/></office:automatic-styles>'
               '<office:master-styles><style:master-page style:name="Standard" style:page-layout-name="pm1">'
               '<style:header><text:p>Running head text</text:p></style:header></style:master-page>'
               '</office:master-styles>', "", "<text:p>Body text.</text:p>"),
    "endnote": ("", "", '<text:p>Text with an endnote.<text:note text:id="n1" text:note-class="endnote">'
                        '<text:note-citation>i</text:note-citation><text:note-body>'
                        '<text:p>The endnote text.</text:p></text:note-body></text:note></text:p>'),
}


def risk_set(tmp: str, office: tuple) -> list[str]:
    work = os.path.join(tmp, "risks")
    os.makedirs(work)
    target = os.path.join(OUT, "libreoffice-word")
    os.makedirs(target, exist_ok=True)
    names = []
    for name, (styles, changes, body) in RISKS.items():
        with open(os.path.join(work, name + ".fodt"), "w", encoding="utf-8") as f:
            f.write(ODF.format(styles=styles, changes=changes, body=body))
        run(*office, "docx:MS Word 2007 XML", name + ".fodt", cwd=work)
        shutil.copyfile(os.path.join(work, name + ".docx"), os.path.join(target, name + ".docx"))
        names.append(f"libreoffice-word/{name}.docx")
    return names


def odt_set(tmp: str, office: tuple) -> list[str]:
    """OpenDocument text files (1.8.0) saved by LibreOffice itself: the whole story, the
    story with real footnotes, the features chapter, and the risky features (tests/fixtures/
    real_tools/libreoffice-odt/)."""
    work = os.path.join(tmp, "odt")
    os.makedirs(work)
    with open(os.path.join(work, "book.md"), "w", encoding="utf-8") as f:
        f.write(book_markdown())
    run("pandoc", "-f", "markdown-smart", "book.md", "-o", "book.docx", cwd=work)
    run(*office, "odt", "book.docx", cwd=work)
    shutil.copyfile(os.path.join(work, "book.odt"), os.path.join(OUT, "libreoffice.odt"))
    names = ["libreoffice.odt"]
    # The story with footnotes: the approved chapters are the pandoc Word files in footnotes/.
    with open(os.path.join(EXAMPLE, "manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    book = []
    for c, ch in enumerate(manifest["chapters"]):
        read = readers.read_document(os.path.join(EXAMPLE, ch["source"]), ch["source"])
        paras, notes = [], []
        for p, para in enumerate(read.paragraphs):
            if (c, p) in FOOTNOTES:
                paras.append(f"{para.text}[^n{c}{p}]")
                notes.append(f"[^n{c}{p}]: {FOOTNOTES[(c, p)]}")
            else:
                paras.append(para.text)
        book += ["# " + ch["heading"]] + paras + notes
    with open(os.path.join(work, "notes.md"), "w", encoding="utf-8") as f:
        f.write("\n\n".join(book) + "\n")
    run("pandoc", "-f", "markdown-smart", "notes.md", "-o", "notes.docx", cwd=work)
    run(*office, "odt", "notes.docx", cwd=work)
    shutil.copyfile(os.path.join(work, "notes.odt"), os.path.join(OUT, "libreoffice-footnotes.odt"))
    names.append("libreoffice-footnotes.odt")
    with open(os.path.join(work, "features.md"), "w", encoding="utf-8") as f:
        f.write(FEATURES)
    with open(os.path.join(work, "picture.png"), "wb") as f:
        f.write(tiny_png())
    run("pandoc", "-f", "markdown-smart", "features.md", "-o", "features.docx", cwd=work)
    run(*office, "odt", "features.docx", cwd=work)
    shutil.copyfile(os.path.join(work, "features.odt"), os.path.join(OUT, "features-libreoffice.odt"))
    names.append("features-libreoffice.odt")
    target = os.path.join(OUT, "libreoffice-odt")
    os.makedirs(target, exist_ok=True)
    for name, (styles, changes, body) in RISKS.items():
        with open(os.path.join(work, name + ".fodt"), "w", encoding="utf-8") as f:
            f.write(ODF.format(styles=styles, changes=changes, body=body))
        run(*office, "odt", name + ".fodt", cwd=work)
        shutil.copyfile(os.path.join(work, name + ".odt"), os.path.join(target, name + ".odt"))
        names.append(f"libreoffice-odt/{name}.odt")
    return names


def run(*args: str, cwd: str) -> None:
    subprocess.run(args, cwd=cwd, check=True, stdout=subprocess.DEVNULL, timeout=300)


def version(*args: str) -> str:
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout.splitlines()[0].strip()


def main() -> int:
    if sys.argv[1:] == ["--odt"]:
        for tool in ("pandoc", "soffice"):
            if not shutil.which(tool):
                print(f"{tool} is not installed; nothing was written.")
                return 2
        with tempfile.TemporaryDirectory() as tmp:
            office = ("soffice", "-env:UserInstallation=file://" + os.path.join(tmp, "profile"),
                      "--headless", "--convert-to")
            names = odt_set(tmp, office)
            soffice = version("soffice", "--version")
        tools_txt = os.path.join(OUT, "TOOLS.txt")
        with open(tools_txt, encoding="utf-8") as f:
            text = f.read()
        line = f"OpenDocument files (libreoffice*.odt, features-libreoffice.odt, libreoffice-odt/) made with --odt by:\n  {soffice}\n"
        if line not in text:
            with open(tools_txt, "a", encoding="utf-8", newline="\n") as f:
                f.write(line)
        print(f"Wrote {len(names)} files to {OUT}")
        return 0
    for tool in ("pandoc", "soffice", "ebook-convert"):
        if not shutil.which(tool):
            print(f"{tool} is not installed; nothing was written.")
            return 2
    os.makedirs(OUT, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "book.md"), "w", encoding="utf-8") as f:
            f.write(book_markdown())
        # Word files have no title metadata (pandoc would add a title paragraph);
        # "-smart" keeps straight quotes as typed, plain "markdown" curls them.
        run("pandoc", "-f", "markdown-smart", "book.md", "-o", "pandoc.docx", cwd=tmp)
        run("pandoc", "-f", "markdown", "book.md", "-o", "pandoc-smart-quotes.docx", cwd=tmp)
        epub = ("pandoc", "-f", "markdown-smart", "book.md", "--metadata", f"title={TITLE}")
        run(*epub, "-t", "epub3", "-o", "pandoc-epub3-title-page.epub", cwd=tmp)
        run(*epub, "-t", "epub2", "--epub-title-page=false", "-o", "pandoc-epub2.epub", cwd=tmp)
        # LibreOffice: open pandoc's Word file, save it as LibreOffice's own Word file and EPUB.
        profile = "file://" + os.path.join(tmp, "profile")
        office = ("soffice", f"-env:UserInstallation={profile}", "--headless", "--convert-to")
        run(*office, "odt", "pandoc.docx", cwd=tmp)
        os.replace(os.path.join(tmp, "pandoc.odt"), os.path.join(tmp, "libreoffice.odt"))
        run(*office, "docx:MS Word 2007 XML", "libreoffice.odt", cwd=tmp)
        run(*office, "epub", "libreoffice.odt", cwd=tmp)
        names = ["pandoc.docx", "pandoc-smart-quotes.docx", "pandoc-epub3-title-page.epub",
                 "pandoc-epub2.epub", "libreoffice.docx", "libreoffice.epub"]
        for name in names:
            shutil.copyfile(os.path.join(tmp, name), os.path.join(OUT, name))
        names += footnote_set(tmp, office)
        names += feature_set(tmp, office)
        names += risk_set(tmp, office)
        names += odt_set(tmp, office)
        # Calibre: its default EPUB (with the cover picture it generates) from pandoc's Word files.
        for source, target in (("pandoc.docx", "calibre.epub"),
                               (os.path.join("features", "features-pandoc.docx"), "features-calibre.epub")):
            run("ebook-convert", source, target, cwd=tmp)
            shutil.copyfile(os.path.join(tmp, target), os.path.join(OUT, target))
            names.append(target)
    with open(os.path.join(OUT, "TOOLS.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("Made by tools/make_real_tool_fixtures.py from the artificial example story with:\n"
                f"  {version('pandoc', '--version')}\n  {version('soffice', '--version')}\n"
                f"  {version('ebook-convert', '--version')}\n")
    print(f"Wrote {len(names)} files to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
