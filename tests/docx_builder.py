"""Build tiny synthetic .docx files (standard library only) for tests/examples."""

from __future__ import annotations

import zipfile
from xml.sax.saxutils import escape

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
FIXED_TIME = (2024, 1, 1, 0, 0, 0)

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

DEFAULT_STYLES = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="{W_NS}">
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/></w:style>
</w:styles>"""


def para(text: str, style: str | None = None) -> str:
    """One paragraph; a tab character becomes <w:tab/>."""
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    runs = []
    for i, piece in enumerate(text.split("\t")):
        if i:
            runs.append("<w:r><w:tab/></w:r>")
        if piece:
            runs.append(f'<w:r><w:t xml:space="preserve">{escape(piece)}</w:t></w:r>')
    return f"<w:p>{ppr}{''.join(runs)}</w:p>"


def make_docx(path, blocks, styles_xml: str | None = DEFAULT_STYLES, *, doc_rels: str | None = DOC_RELS,
              extra_parts: dict | None = None) -> None:
    """blocks: plain strings become paragraphs; strings starting with '<' are raw XML.

    styles_xml=None omits word/styles.xml; doc_rels=None omits the document's
    relationship list; extra_parts adds or replaces other package parts.
    """
    body = "".join(b if b.startswith("<") else para(b) for b in blocks)
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                f'<w:document xmlns:w="{W_NS}"><w:body>{body}<w:sectPr/></w:body></w:document>')
    parts = {"[Content_Types].xml": CONTENT_TYPES, "_rels/.rels": ROOT_RELS,
             "word/_rels/document.xml.rels": doc_rels, "word/document.xml": document,
             "word/styles.xml": styles_xml}
    parts.update(extra_parts or {})
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in parts.items():
            if data is None:
                continue
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)


# ---- native footnotes and endnotes ---------------------------------------
OFFICE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


def note_ref(number, kind: str = "footnote") -> str:
    """A run holding a native note reference, as Word writes it."""
    return (f'<w:r><w:rPr><w:rStyle w:val="{kind.capitalize()}Reference"/></w:rPr>'
            f'<w:{kind}Reference w:id="{number}"/></w:r>')


def note_part(notes: dict, kind: str = "footnote", separators: bool = True) -> str:
    """word/footnotes.xml or word/endnotes.xml. notes maps a number to a list of
    paragraphs (plain text, or raw XML when the item starts with '<')."""
    items = []
    if separators:   # Word always writes these two special entries
        items.append(f'<w:{kind} w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:{kind}>')
        items.append(f'<w:{kind} w:type="continuationSeparator" w:id="0"><w:p><w:r>'
                     f'<w:continuationSeparator/></w:r></w:p></w:{kind}>')
    for number, paragraphs in notes.items():
        body = []
        for i, text in enumerate(paragraphs):
            if text.startswith("<"):
                body.append(text)
                continue
            mark = (f'<w:r><w:rPr><w:rStyle w:val="{kind.capitalize()}Reference"/></w:rPr><w:{kind}Ref/></w:r>'
                    '<w:r><w:t xml:space="preserve"> </w:t></w:r>') if i == 0 else ""
            body.append(f'<w:p>{mark}<w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>')
        items.append(f'<w:{kind} w:id="{number}">{"".join(body)}</w:{kind}>')
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<w:{kind}s xmlns:w="{W_NS}">{"".join(items)}</w:{kind}s>')


def make_docx_with_notes(path, blocks, footnotes: dict | None = None, endnotes: dict | None = None,
                         *, footnotes_xml: str | None = None, endnotes_xml: str | None = None) -> None:
    """A .docx whose document has footnote and/or endnote parts."""
    rels = ['<Relationship Id="rId1" Type="' + OFFICE_REL + 'styles" Target="styles.xml"/>']
    parts = {}
    for kind, notes, raw in (("footnote", footnotes, footnotes_xml), ("endnote", endnotes, endnotes_xml)):
        if notes is None and raw is None:
            continue
        rels.append(f'<Relationship Id="rId{len(rels) + 1}" Type="{OFFICE_REL}{kind}s" Target="{kind}s.xml"/>')
        parts[f"word/{kind}s.xml"] = raw if raw is not None else note_part(notes, kind)
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                + "".join(rels) + "</Relationships>")
    make_docx(path, blocks, doc_rels=doc_rels, extra_parts=parts)


# ---- Strict Open XML (1.8.0) ----------------------------------------------
TO_STRICT = {
    W_NS: "http://purl.oclc.org/ooxml/wordprocessingml/main",
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships":
        "http://purl.oclc.org/ooxml/officeDocument/relationships",
    "http://schemas.openxmlformats.org/officeDocument/2006/math": "http://purl.oclc.org/ooxml/officeDocument/math",
    "http://schemas.openxmlformats.org/drawingml/2006/main": "http://purl.oclc.org/ooxml/drawingml/main",
    "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing":
        "http://purl.oclc.org/ooxml/drawingml/wordprocessingDrawing",
    "http://schemas.openxmlformats.org/drawingml/2006/picture": "http://purl.oclc.org/ooxml/drawingml/picture",
}


def to_strict(source, target) -> None:
    """Copy a .docx, rewriting its namespaces and relationship types the way a
    file saved as "Strict Open XML Document" names them. (No free program here
    writes Strict files, so the tests make them from ordinary ones.)"""
    with zipfile.ZipFile(source) as zin, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info)
            if info.filename.endswith((".xml", ".rels")):
                text = data.decode("utf-8")
                for old, new in TO_STRICT.items():
                    text = text.replace(old, new)
                data = text.encode("utf-8")
            zout.writestr(info, data)
