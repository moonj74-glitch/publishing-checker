"""Build tiny synthetic OpenDocument text files (standard library only) for tests."""

from __future__ import annotations

import zipfile
from xml.sax.saxutils import escape

FIXED_TIME = (2024, 1, 1, 0, 0, 0)
NAMESPACES = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
    'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
    'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
    'xmlns:xlink="http://www.w3.org/1999/xlink" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" '
    'xmlns:math="http://www.w3.org/1998/Math/MathML" '
    'xmlns:loext="urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0"')
MANIFEST = ('<?xml version="1.0" encoding="UTF-8"?>\n<manifest:manifest '
            'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3">'
            '<manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/>'
            '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
            '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>'
            '{entries}</manifest:manifest>')


def p(text: str, style: str | None = None) -> str:
    attr = f' text:style-name="{style}"' if style else ""
    return f"<text:p{attr}>{escape(text)}</text:p>"


def h(text: str, level: int = 1) -> str:
    return f'<text:h text:outline-level="{level}">{escape(text)}</text:h>'


def content_xml(body: str, automatic_styles: str = "", text_attrs: str = "", body_wrapper=None) -> str:
    inner = f"<office:text{text_attrs}>{body}</office:text>"
    if body_wrapper:
        inner = body_wrapper
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-content {NAMESPACES} office:version="1.3">'
            f"<office:automatic-styles>{automatic_styles}</office:automatic-styles>"
            f"<office:body>{inner}</office:body></office:document-content>")


def styles_xml(styles: str = "", master: str = "", outline: str = "", fonts: str = "") -> str:
    outline_xml = outline or ('<text:outline-style style:name="Outline">'
                              '<text:outline-level-style text:level="1" style:num-format=""/>'
                              '</text:outline-style>')
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-styles {NAMESPACES} office:version="1.3">'
            f"<office:font-face-decls>{fonts}</office:font-face-decls>"
            f"<office:styles>{styles}{outline_xml}</office:styles>"
            f"<office:master-styles>{master}</office:master-styles></office:document-styles>")


def make_odt(path, body: str = "", *, automatic_styles: str = "", styles: str | None = None,
             content: str | None = None, mimetype: str | None = "application/vnd.oasis.opendocument.text",
             manifest: str | None = None, manifest_entries: str = "", extra: dict | None = None) -> None:
    """body: raw office:text content (use p() and h()); styles: whole styles.xml text."""
    members = {}
    if mimetype is not None:
        members["mimetype"] = mimetype
    members["META-INF/manifest.xml"] = manifest if manifest is not None else MANIFEST.format(entries=manifest_entries)
    members["content.xml"] = content if content is not None else content_xml(body, automatic_styles)
    members["styles.xml"] = styles if styles is not None else styles_xml()
    members.update(extra or {})
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            if data is None:
                continue
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.compress_type = zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED
            zf.writestr(info, data)


def book_odt(path, chapters, headings_as_h: bool = True, **kw) -> None:
    """A book: each chapter heading (as text:h, or text:p) and its paragraphs."""
    body = "".join((h(heading) if headings_as_h else p(heading)) + "".join(p(t) for t in paras)
                   for heading, paras in chapters)
    make_odt(path, body, **kw)
