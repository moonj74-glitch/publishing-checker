"""Build tiny synthetic OpenDocument text (.odt) files (standard library only) for tests."""

from __future__ import annotations

import zipfile
from xml.sax.saxutils import escape

FIXED_TIME = (2024, 1, 1, 0, 0, 0)
NAMESPACES = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
    'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
    'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
    'xmlns:xlink="http://www.w3.org/1999/xlink" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" '
    'xmlns:loext="urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0" '
    'office:version="1.3"')
# LibreOffice's default: headings are not numbered.
OUTLINE = ('<text:outline-style style:name="Outline">'
           + "".join(f'<text:outline-level-style text:level="{n}" style:num-format=""/>' for n in range(1, 11))
           + "</text:outline-style>")
MANIFEST = ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
            'manifest:version="1.3"><manifest:file-entry manifest:full-path="/" '
            'manifest:media-type="application/vnd.oasis.opendocument.text"/>'
            '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
            '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>'
            '{extra}</manifest:manifest>')


def p(text: str, style: str = "Standard") -> str:
    return f'<text:p text:style-name="{style}">{escape(text)}</text:p>'


def h(text: str, level: int = 1) -> str:
    return f'<text:h text:style-name="Heading_20_{level}" text:outline-level="{level}">{escape(text)}</text:h>'


def footnote(text: str, kind: str = "footnote", n: int = 1) -> str:
    return (f'<text:note text:id="ftn{n}" text:note-class="{kind}"><text:note-citation>{n}</text:note-citation>'
            f'<text:note-body><text:p text:style-name="Footnote">{escape(text)}</text:p></text:note-body></text:note>')


def make_odt(path, body: list[str] | str, *, auto_styles: str = "", styles: str = "", outline: str = OUTLINE,
             master: str = "", mimetype: str = "application/vnd.oasis.opendocument.text",
             manifest_extra: str = "", text_attrs: str = "", extra: dict | None = None) -> None:
    """body: plain strings become paragraphs; strings starting with '<' are raw XML."""
    if isinstance(body, str):
        body = [body]
    xml = "".join(b if b.startswith("<") else p(b) for b in body)
    content = (f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-content {NAMESPACES}>'
               f"<office:automatic-styles>{auto_styles}</office:automatic-styles>"
               f'<office:body><office:text{text_attrs}><text:sequence-decls/>{xml}</office:text></office:body>'
               "</office:document-content>")
    styles_xml = (f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-styles {NAMESPACES}>'
                  f'<office:styles><style:style style:name="Standard" style:family="paragraph"/>{styles}{outline}'
                  f"</office:styles><office:master-styles>{master}</office:master-styles></office:document-styles>")
    members = {"mimetype": mimetype, "content.xml": content, "styles.xml": styles_xml,
               "META-INF/manifest.xml": MANIFEST.format(extra=manifest_extra)}
    members.update(extra or {})
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            if data is None:
                continue
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.compress_type = zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED
            zf.writestr(info, data)


def book_odt(path, chapters, **kw) -> None:
    """Each chapter: a level-1 heading, then its paragraphs."""
    make_odt(path, [x for heading, body in chapters for x in [h(heading)] + list(body)], **kw)
