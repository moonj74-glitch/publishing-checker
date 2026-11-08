"""Build tiny synthetic EPUB files (standard library only) for tests."""

from __future__ import annotations

import zipfile
from xml.sax.saxutils import escape

FIXED_TIME = (2024, 1, 1, 0, 0, 0)

CONTAINER = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""


def xhtml(body: str, title: str = "Book", head: str = "") -> str:
    """An XHTML content document; body is raw XHTML (use paras() for plain paragraphs)."""
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
            f"<head><title>{escape(title)}</title>{head}</head><body>{body}</body></html>")


def paras(lines, heading_tag: str = "h1", headings=()) -> str:
    """Paragraph markup: lines found in headings become <h1>, the rest <p>."""
    return "".join(f"<{heading_tag}>{escape(t)}</{heading_tag}>" if t in headings else f"<p>{escape(t)}</p>"
                   for t in lines)


def make_epub(path, documents, *, css: str | None = None, linear=None, extra=None, opf=None,
              container=CONTAINER, mimetype="application/epub+zip", spine_extra="") -> None:
    """documents: list of (file name, full XHTML text). linear: {file name: "no"}.
    extra: additional members {name: text}; opf replaces the package document."""
    items, refs = [], []
    for i, (name, _) in enumerate(documents):
        items.append(f'<item id="d{i}" href="{name}" media-type="application/xhtml+xml"/>')
        lin = f' linear="{linear[name]}"' if linear and name in linear else ""
        refs.append(f'<itemref idref="d{i}"{lin}/>')
    if css is not None:
        items.append('<item id="css" href="style.css" media-type="text/css"/>')
    package = opf or ('<?xml version="1.0" encoding="UTF-8"?>\n'
                      '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
                      '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">x</dc:identifier>'
                      '<dc:title>Test Book</dc:title><dc:language>en</dc:language></metadata>'
                      f'<manifest>{"".join(items)}</manifest><spine>{"".join(refs)}{spine_extra}</spine></package>')
    members = {}
    if mimetype is not None:
        members["mimetype"] = mimetype
    if container is not None:
        members["META-INF/container.xml"] = container
    members["OEBPS/content.opf"] = package
    for name, text in documents:
        members[f"OEBPS/{name}"] = text
    if css is not None:
        members["OEBPS/style.css"] = css
    members.update(extra or {})
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.compress_type = zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED
            zf.writestr(info, data)


def book_epub(path, chapters, front=(), **kw) -> None:
    """One XHTML document per chapter: <h1>heading</h1> then <p> paragraphs."""
    docs = []
    if front:
        docs.append(("front.xhtml", xhtml(paras(front))))
    for n, (heading, body) in enumerate(chapters, start=1):
        docs.append((f"chapter{n:02}.xhtml", xhtml(f"<h1>{escape(heading)}</h1>" + paras(body))))
    make_epub(path, docs, **kw)
