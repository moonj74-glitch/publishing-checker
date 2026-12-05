"""Read an OpenDocument Text file (.odt) into paragraphs (version 1.8.0).

The same rules as the Word reader apply: the file is only read, every limit is
enforced before work is done, anything that cannot be read completely is an
ERROR, and content that is present but not compared is named (NOT_CHECKED),
which turns a PASS into PASS (LIMITED COVERAGE).

What is read: content.xml's office:text, in document order. Paragraphs and
headings are paragraphs; tables are read row by row, cell by cell; sections,
list items and index bodies (a generated table of contents, as last saved) are
read in place; footnotes and endnotes are compared exactly like Word's native
notes ([footnote] at the reference, "[footnote text] ..." after the paragraph).

Every element of the text is read, skipped with a reason (METADATA), reported
by the feature scan (ERROR or NOT_CHECKED), or named as unrecognised content.
A final backstop reports any text that was not read ("Omitted text", ERROR).
"""

from __future__ import annotations

import io
import posixpath
import zipfile
from xml.etree import ElementTree as ET

from .docx_limits import XMLBudget, preflight
from .findings import ERROR, NOTE, Finding, Paragraph
from .limits import ResourceLimit
from .normalize import normalize
from . import notes as note_text

MIMETYPE = b"application/vnd.oasis.opendocument.text"
OTHER_MIMETYPES = {
    b"application/vnd.oasis.opendocument.text-master":
        "is an OpenDocument master document, whose chapters are stored in separate linked files. "
        "Export it as one ordinary .odt (File > Export) and check that copy.",
    b"application/vnd.oasis.opendocument.text-template":
        "is an OpenDocument template, not a document. Create a document from it and check that.",
}

OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
FO = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
SVG = "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
MANIFEST = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
XLINK = "http://www.w3.org/1999/xlink"
MATHML = "http://www.w3.org/1998/Math/MathML"
FORMULA_TYPE = "application/vnd.oasis.opendocument.formula"

PREFIXES = {OFFICE: "office", TEXT: "text", TABLE: "table", DRAW: "draw", STYLE: "style",
            FO: "fo", SVG: "svg", MATHML: "math",
            "urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0": "loext",
            "urn:oasis:names:tc:opendocument:xmlns:form:1.0": "form"}


def _t(local: str) -> str:
    return "{%s}%s" % (TEXT, local)


def _o(local: str) -> str:
    return "{%s}%s" % (OFFICE, local)


def _tb(local: str) -> str:
    return "{%s}%s" % (TABLE, local)


def _s(local: str) -> str:
    return "{%s}%s" % (STYLE, local)


def _qname(el: ET.Element) -> str:
    tag = el.tag if isinstance(el.tag, str) else "(non-element node)"
    if tag.startswith("{"):
        ns, local = tag[1:].split("}", 1)
        prefix = PREFIXES.get(ns)
        return f"{prefix}:{local}" if prefix else f"{{{ns}}}{local}"
    return tag


def _has_text(el: ET.Element) -> bool:
    for sub in el.iter():
        if normalize(sub.text or "") or (sub is not el and normalize(sub.tail or "")):
            return True
    return False


# ---- What the reader knows ---------------------------------------------------
# Harmless metadata, with the reason it can be skipped. Any text found inside
# is still caught by the omitted-text backstop.
METADATA = {
    _t("soft-page-break"): "page-break position cached by the word processor",
    _t("bookmark"): "invisible bookmark anchor",
    _t("bookmark-start"): "invisible bookmark anchor",
    _t("bookmark-end"): "invisible bookmark anchor",
    _t("reference-mark"): "invisible cross-reference anchor",
    _t("reference-mark-start"): "invisible cross-reference anchor",
    _t("reference-mark-end"): "invisible cross-reference anchor",
    _t("toc-mark"): "index entry marker (not displayed)",
    _t("toc-mark-start"): "index entry marker (not displayed)",
    _t("toc-mark-end"): "index entry marker (not displayed)",
    _t("alphabetical-index-mark"): "index entry marker (not displayed)",
    _t("alphabetical-index-mark-start"): "index entry marker (not displayed)",
    _t("alphabetical-index-mark-end"): "index entry marker (not displayed)",
    _t("user-index-mark"): "index entry marker (not displayed)",
    _t("user-index-mark-start"): "index entry marker (not displayed)",
    _t("user-index-mark-end"): "index entry marker (not displayed)",
    _o("annotation-end"): "end of a comment's range (comments are reported separately)",
    _t("variable-decls"): "variable declarations (values are shown by fields)",
    _t("sequence-decls"): "numbering-sequence declarations (values are shown by fields)",
    _t("user-field-decls"): "user field declarations (values are shown by fields)",
    _t("dde-connection-decls"): "data-link declarations (values are shown by fields)",
    _o("forms"): "form definitions (form controls are reported separately)",
    _tb("calculation-settings"): "table calculation settings",
    _tb("content-validations"): "table input rules",
    _tb("label-ranges"): "table label ranges",
    _t("alphabetical-index-auto-mark-file"): "index concordance file reference",
    _tb("table-column"): "table column formatting",
    _tb("table-columns"): "table column formatting",
    _tb("table-column-group"): "table column formatting",
    _tb("table-header-columns"): "table column formatting",
}
# Index sources hold templates and settings, not displayed text; the generated
# index itself is in text:index-body and is read.
INDEXES = {_t(n) for n in ("table-of-content", "illustration-index", "table-index", "object-index",
                           "user-index", "alphabetical-index", "bibliography")}
INDEX_SOURCES = {_t(n) for n in ("table-of-content-source", "illustration-index-source",
                                 "table-index-source", "object-index-source", "user-index-source",
                                 "alphabetical-index-source", "bibliography-source")}
# Fields: their text is the value as last saved, like Word field results.
FIELDS = {_t(n) for n in (
    "date", "time", "page-number", "page-continuation", "page-count", "chapter", "sequence",
    "sequence-ref", "bookmark-ref", "reference-ref", "note-ref", "title", "subject", "author-name",
    "author-initials", "file-name", "template-name", "sheet-name", "initial-creator", "creator",
    "creation-date", "creation-time", "description", "keywords", "word-count", "character-count",
    "paragraph-count", "table-count", "image-count", "object-count", "variable-get",
    "variable-input", "variable-set", "user-field-get", "user-field-input", "expression",
    "text-input", "drop-down", "placeholder", "database-display", "database-name",
    "database-row-number", "sender-firstname", "sender-lastname", "sender-initials", "sender-title",
    "sender-position", "sender-email", "sender-phone-private", "sender-fax", "sender-company",
    "sender-phone-work", "sender-street", "sender-city", "sender-postal-code", "sender-country",
    "sender-state-or-province", "user-defined", "page-variable-get", "page-variable-set",
    "bibliography-mark", "conditional-text", "printed-by", "print-date", "print-time",
    "creation-time", "editing-cycles", "editing-duration", "modification-date",
    "modification-time", "creator", "script", "execute-macro", "hidden-paragraph-count",
    "meta-field")}
INLINE_WRAPPERS = {_t("span"), _t("a"), _t("meta"), _t("ruby-base")}
TRACKED = {_t("change"), _t("change-start"), _t("change-end")}
DRAWINGS = {"{%s}%s" % (DRAW, n) for n in (
    "frame", "a", "g", "custom-shape", "rect", "ellipse", "circle", "line", "polyline", "polygon",
    "regular-polygon", "path", "connector", "caption", "measure", "control", "page-thumbnail")}
LINKED = {_t("section-source"), _t("dde-source"), _tb("table-source"), _o("dde-source")}
HEADERS = {_s(n) for n in ("header", "header-left", "header-first", "footer", "footer-left",
                           "footer-first")}
HEADER_FIELDS = {_t("page-number"), _t("page-count"), _t("chapter"), _t("page-continuation")}
SYMBOL_FONTS = {"symbol", "wingdings", "wingdings 2", "wingdings 3", "webdings", "zapf dingbats",
                "marlett", "mt extra", "opensymbol"}


class OdtProblem(ValueError):
    """The file cannot be read as an OpenDocument text (becomes an ERROR finding)."""


class _Styles:
    """Which named styles hide text, number paragraphs or use a symbol font.

    Styles inherit from their parent (style:parent-style-name); the default
    style of a family applies under every style of that family. Hidden text is
    conservative: any level of the chain that hides text counts.
    """

    def __init__(self, roots: list, fonts: dict):
        self.records: dict = {}
        self.default: dict = {}
        self.cache: dict = {}
        self.fonts = fonts
        for root in roots:
            if root is None:
                continue
            for container_name in ("styles", "automatic-styles"):
                for container in root.findall(_o(container_name)):
                    for el in container:
                        if el.tag == _s("style"):
                            name = el.get(_s("name"))
                            family = el.get(_s("family"), "")
                            if name:
                                if len(self.records) > 20000:
                                    raise ResourceLimit("Too many document styles.")
                                self.records[family, name] = self._record(el)
                        elif el.tag == _s("default-style"):
                            self.default[el.get(_s("family"), "")] = self._record(el)

    def _record(self, el: ET.Element):
        hidden, symbols = False, set()
        for props in el.findall(_s("text-properties")):
            if props.get(_t("display")) in ("none", "condition"):
                hidden = True
            for attr in ("font-name", "font-name-asian", "font-name-complex"):
                font = props.get(_s(attr))
                if font and self.fonts.get(font):
                    symbols.add(self.fonts[font])
            family = props.get("{%s}font-family" % FO)
            if family and family.strip("'\" ").lower() in SYMBOL_FONTS:
                symbols.add(family.strip("'\" "))
        listed = el.get(_s("list-style-name"))
        return (el.get(_s("parent-style-name")), hidden, bool(listed) if listed is not None else None,
                frozenset(symbols))

    def resolve(self, family: str, name: str | None):
        key = (family, name)
        if key in self.cache:
            return self.cache[key]
        hidden, numbered, symbols, seen = False, None, set(), set()
        current = name
        while current and (family, current) in self.records and current not in seen:
            if len(seen) >= 64:
                raise ResourceLimit("Style inheritance exceeds the safety limit.")
            seen.add(current)
            current, h, n, sym = self.records[family, current]
            hidden |= h
            if numbered is None:
                numbered = n
            symbols |= sym
        if family in self.default:
            _, h, n, sym = self.default[family]
            hidden |= h
            if numbered is None:
                numbered = n
            symbols |= sym
        result = (hidden, bool(numbered), frozenset(symbols))
        self.cache[key] = result
        return result


def _font_faces(roots: list) -> dict:
    """Font face name -> family name, for symbol fonts only."""
    found = {}
    for root in roots:
        if root is None:
            continue
        for decls in root.findall(_o("font-face-decls")):
            for face in decls.findall(_s("font-face")):
                name = face.get(_s("name"))
                family = (face.get("{%s}font-family" % SVG) or name or "").strip("'\" ")
                if name and (family.lower() in SYMBOL_FONTS or face.get(_s("font-charset")) == "x-symbol"):
                    found[name] = family
    return found


def _outline_numbered(styles_root: ET.Element | None) -> set:
    """Outline (heading) levels that show an automatic number."""
    levels = set()
    if styles_root is None:
        return levels
    for outline in styles_root.iter(_t("outline-style")):
        for level in outline.findall(_t("outline-level-style")):
            if (level.get(_s("num-format")) or level.get(_s("num-prefix")) or level.get(_s("num-suffix"))
                    or level.get(_t("bullet-char"))):
                levels.add(level.get(_t("level"), "1"))
    return levels


class _Extractor:
    def __init__(self, styles: _Styles, outline: set, objects: dict):
        self.styles = styles
        self.outline = outline
        self.objects = objects        # embedded object folder -> media type
        self.paragraphs: list[Paragraph] = []
        self.consumed: set = set()    # (id(element), "text" | "tail") read into the text
        self.excluded: set = set()    # id() of elements whose whole subtree is reported or not displayed
        self.counts: dict = {}
        self.unrecognized: dict = {}  # (name, position) -> [count, has text]
        self.hidden: list[str] = []
        self.numbered: list[str] = []
        self.symbol_fonts: set = set()
        self.note_problems: list[str] = []
        self.note_counts = {kind: 0 for kind in note_text.KINDS}
        self.in_note: str | None = None
        self.note_paragraphs: list[str] = []
        self.body_count = 0
        self.tables = 0

    def count(self, key: str, n: int = 1) -> None:
        self.counts[key] = self.counts.get(key, 0) + n

    def unrecognised(self, el: ET.Element, position: str) -> None:
        entry = self.unrecognized.setdefault((_qname(el), position), [0, False])
        entry[0] += 1
        entry[1] = entry[1] or _has_text(el)

    def exclude(self, el: ET.Element) -> None:
        self.excluded.add(id(el))

    # ---- block level
    def blocks(self, container: ET.Element, where: str, position: str = "between paragraphs",
               hidden: bool = False) -> None:
        for child in container:
            self.block(child, where, position, hidden)

    def block(self, el: ET.Element, where: str, position: str, hidden: bool) -> None:
        tag = el.tag
        if tag in (_t("p"), _t("h")):
            self.paragraph(el, where, hidden)
        elif tag == _t("list"):
            self.count("list_items", sum(1 for _ in el.iter(_t("list-item"))))
            self.list(el, where, hidden)
        elif tag == _t("numbered-paragraph"):
            self.numbered.append(normalize(" ".join(el.itertext())) or "(empty paragraph)")
            for child in el:
                if child.tag == _t("number"):
                    self.exclude(child)
                else:
                    self.block(child, where, position, hidden)
        elif tag == _tb("table"):
            self.table(el, hidden)
        elif tag == _t("section"):
            self.section(el, where, position, hidden)
        elif tag in INDEXES:
            self.count("index")
            for child in el:
                if child.tag in INDEX_SOURCES:
                    self.exclude(child)
                elif child.tag == _t("index-body"):
                    self.index_body(child, where, hidden)
                else:
                    self.unrecognised(child, "in an index")
        elif tag == _t("tracked-changes"):
            if el.find(_t("changed-region")) is not None:
                self.count("tracked", sum(1 for _ in el.iter(_t("changed-region"))))
            self.exclude(el)
        elif tag in TRACKED:
            self.count("tracked_marks")
        elif tag in METADATA:
            pass
        elif tag in DRAWINGS:
            self.drawing(el)
        elif tag in LINKED:
            self.count("linked")
            self.exclude(el)
        elif tag == "{%s}math" % MATHML:
            self.count("math")
            self.exclude(el)
        else:
            self.unrecognised(el, position)

    def index_body(self, body: ET.Element, where: str, hidden: bool) -> None:
        for child in body:
            if child.tag == _t("index-title"):
                self.index_body(child, where, hidden)
            else:
                self.block(child, where, "in an index", hidden)

    def section(self, el: ET.Element, where: str, position: str, hidden: bool) -> None:
        display = el.get(_t("display"))
        if display in ("none", "condition") or el.get(_t("condition")):
            hidden = True
            self.count("hidden_sections")
        section_style = el.get(_t("style-name"))
        if section_style and self.styles.resolve("section", section_style)[0]:
            hidden = True
        self.blocks(el, where, "in a section", hidden)

    def list(self, el: ET.Element, where: str, hidden: bool) -> None:
        for child in el:
            if child.tag in (_t("list-item"), _t("list-header")):
                for item in child:
                    if item.tag == _t("number"):
                        self.exclude(item)
                    elif item.tag == _t("list"):
                        self.list(item, where, hidden)
                    elif item.tag in (_t("p"), _t("h")):
                        self.paragraph(item, where, hidden, listed=child.tag == _t("list-item"))
                    else:
                        self.block(item, where, "in a list item", hidden)
            elif child.tag in METADATA:
                pass
            else:
                self.unrecognised(child, "in a list")

    def table(self, tbl: ET.Element, hidden: bool) -> None:
        self.tables += 1
        number, rows = self.tables, [0]

        def rows_in(container: ET.Element) -> None:
            for child in container:
                tag = child.tag
                if tag == _tb("table-row"):
                    rows[0] += 1
                    self.row(child, number, rows[0], hidden)
                elif tag in (_tb("table-header-rows"), _tb("table-rows"), _tb("table-row-group")):
                    rows_in(child)
                elif tag in METADATA:
                    pass
                elif tag in (_tb("title"), _tb("desc")):
                    self.exclude(child)   # accessibility description, not displayed
                elif tag in LINKED:
                    self.count("linked")
                    self.exclude(child)
                else:
                    self.unrecognised(child, "in a table")
        rows_in(tbl)

    def row(self, tr: ET.Element, number: int, row_no: int, hidden: bool) -> None:
        cell_no = 0
        for child in tr:
            if child.tag in (_tb("table-cell"), _tb("covered-table-cell")):
                cell_no += 1
                where = f"table {number}, row {row_no}, cell {cell_no}"
                self.blocks(child, where, "in a table cell", hidden)
            elif child.tag in METADATA:
                pass
            else:
                self.unrecognised(child, "in a table row")

    # ---- paragraphs
    def paragraph(self, p: ET.Element, where: str, hidden: bool, listed: bool = False) -> None:
        style = p.get(_t("style-name"))
        p_hidden, p_numbered, symbols = self.styles.resolve("paragraph", style)
        p_numbered = p_numbered or listed   # a list item shows a generated bullet or number
        if p.tag == _t("h"):
            level = p.get(_t("outline-level"), "1")
            if level in self.outline and p.get(_t("is-list-header")) != "true":
                p_numbered = True
        if any(child.tag == _t("number") and normalize(child.text or "") for child in p):
            p_numbered = True
        if any(el.tag == _t("hidden-paragraph") for el in p.iter()):
            p_hidden = True
            self.count("hidden_paragraph_fields")
        parts: list = []
        hidden_parts: list = []
        notes: list = []
        self.inline(p, parts, hidden_parts, notes, hidden or p_hidden, symbols)
        from .readers import _NoteRef, _with_note_marks
        text = _with_note_marks([_NoteRef(x[0], None) if isinstance(x, tuple) else x for x in parts])
        if hidden_parts:
            self.hidden.append(normalize("".join(x for x in hidden_parts if isinstance(x, str)))
                               or "(a hidden note reference)")
        if p_numbered:
            self.numbered.append(note_text.display(text) or "(empty paragraph)")
        if self.in_note:
            if notes:
                self.note_problems.append(f"has a {notes[0][0]} inside a {self.in_note}")
            if text:
                self.note_paragraphs.append(text)
            return
        if not text:
            return
        self.body_count += 1
        n = self.body_count
        loc = f"paragraph {n}" + (f" ({where})" if where else "")
        self.paragraphs.append(Paragraph(text, loc))
        for kind, body in notes:
            self.note(kind, body, n, hidden or p_hidden)

    def note(self, kind: str, body: ET.Element | None, n: int, hidden: bool) -> None:
        if body is None:
            self.note_problems.append(f"has a {kind} without note text")
            return
        self.note_counts[kind] += 1
        where = f"{kind} to paragraph {n}"
        self.in_note, self.note_paragraphs = kind, []
        try:
            self.blocks(body, where, "in a note", hidden)
        finally:
            self.in_note = None
        texts, self.note_paragraphs = self.note_paragraphs, []
        for i, text in enumerate(texts):
            loc = where + (f", part {i + 1} of {len(texts)}" if len(texts) > 1 else "")
            self.paragraphs.append(Paragraph(note_text.prefix(kind, i > 0) + text, loc))

    def inline(self, parent: ET.Element, parts: list, hidden_parts: list, notes: list,
               hidden: bool, symbols: frozenset) -> None:
        out = hidden_parts if hidden else parts
        if parent.text:
            self.consumed.add((id(parent), "text"))
            out.append(parent.text)
            if normalize(parent.text) and symbols:
                self.symbol_fonts |= symbols
        for child in parent:
            self.inline_child(child, parts, hidden_parts, notes, hidden, symbols)
            if child.tail:
                self.consumed.add((id(child), "tail"))
                out.append(child.tail)
                if normalize(child.tail) and symbols:
                    self.symbol_fonts |= symbols

    def inline_child(self, child: ET.Element, parts: list, hidden_parts: list, notes: list,
                     hidden: bool, symbols: frozenset) -> None:
        tag = child.tag
        out = hidden_parts if hidden else parts
        if tag in INLINE_WRAPPERS:
            span_hidden, symbols_here = hidden, symbols
            style = child.get(_t("style-name"))
            if style:
                h, _, sym = self.styles.resolve("text", style)
                span_hidden = hidden or h
                symbols_here = symbols | sym
            self.inline(child, parts, hidden_parts, notes, span_hidden, symbols_here)
        elif tag in FIELDS:
            self.count("field")
            if child.get(_t("display")) == "none":
                self.count("hidden_fields")
                self.inline(child, parts, hidden_parts, notes, True, symbols)
            else:
                self.inline(child, parts, hidden_parts, notes, hidden, symbols)
        elif tag == _t("s"):
            try:
                n = int(child.get(_t("c"), "1"))
            except ValueError:
                n = 1
            out.append(" " * max(1, min(n, 1000)))
        elif tag in (_t("tab"), _t("line-break")):
            out.append(" ")
        elif tag == _t("note"):
            kind = child.get(_t("note-class"), "footnote")
            if kind not in note_text.KINDS:
                self.note_problems.append(f"has a note of an unknown kind ({kind})")
                kind = "footnote"
            out.append((kind, None))
            body = None
            for item in child:
                if item.tag == _t("note-citation"):
                    self.exclude(item)    # the note number: not compared, as in Word
                elif item.tag == _t("note-body"):
                    if body is not None:
                        self.note_problems.append(f"has a {kind} with two bodies")
                    body = item
                else:
                    self.unrecognised(item, "in a note")
            if not hidden:
                notes.append((kind, body))
            elif body is not None:
                self.hidden.append(normalize(" ".join(body.itertext())) or "(a hidden note)")
                self.exclude(body)
        elif tag == _t("ruby"):
            self.count("ruby")
            for item in child:
                if item.tag == _t("ruby-base"):
                    self.inline(item, parts, hidden_parts, notes, hidden, symbols)
                elif item.tag != _t("ruby-text"):
                    self.unrecognised(item, "in a phonetic guide")
                # ruby-text is not read: its text is reported as omitted, as in Word
        elif tag == _o("annotation"):
            self.count("comment")
            self.exclude(child)
        elif tag in TRACKED:
            self.count("tracked_marks")
            self.exclude(child)
        elif tag == _t("hidden-text"):
            self.count("hidden_fields")
            value = child.get(_t("string-value"), "")
            self.hidden.append(normalize(value) or "(a hidden-text field)")
            self.exclude(child)
        elif tag == _t("hidden-paragraph"):
            self.exclude(child)
        elif tag == _t("number"):
            self.exclude(child)   # the cached number of a numbered heading (numbering is reported)
        elif tag in DRAWINGS:
            self.drawing(child)
        elif tag in METADATA:
            pass
        elif tag == "{%s}math" % MATHML:
            self.count("math")
            self.exclude(child)
        else:
            self.unrecognised(child, "in a paragraph")

    def drawing(self, el: ET.Element) -> None:
        """A frame or shape: text boxes and shapes with text are an ERROR, equations
        an ERROR, pictures and other objects are not checked."""
        self.exclude(el)
        boxes = [box for box in el.iter("{%s}text-box" % DRAW)]
        shape_text = el.tag != "{%s}frame" % DRAW and any(
            normalize(" ".join(p.itertext())) for p in el.iter(_t("p")))
        if any(_has_text(box) for box in boxes) or shape_text:
            self.count("textbox")
        for obj in el.iter("{%s}object" % DRAW):
            href = (obj.get("{%s}href" % XLINK) or "").strip()
            folder = posixpath.normpath(href[2:] if href.startswith("./") else href).rstrip("/") if href else ""
            if obj.find("{%s}math" % MATHML) is not None or self.objects.get(folder) == FORMULA_TYPE:
                self.count("math")
            else:
                self.count("image")
        for tag in ("image", "object-ole", "plugin", "applet", "floating-frame"):
            self.count("image", sum(1 for _ in el.iter("{%s}%s" % (DRAW, tag))))
        if el.tag == "{%s}control" % DRAW:
            self.count("controls")
        elif el.tag not in ("{%s}frame" % DRAW, "{%s}a" % DRAW, "{%s}g" % DRAW) and not shape_text:
            self.count("image")   # a drawn shape without text


def _header_footer(styles_root: ET.Element | None) -> tuple[int, str]:
    """(header/footer regions with typed text or pictures, first such text)."""
    count, first = 0, ""
    if styles_root is None:
        return 0, ""
    for region in (el for el in styles_root.iter() if el.tag in HEADERS):
        if region.get(_s("display")) == "false":
            continue
        pieces, visual = [], False
        stack = [region]
        while stack:
            el = stack.pop()
            if el.tag in HEADER_FIELDS:
                pieces.append(el.tail or "")
                continue
            if el.tag in DRAWINGS or el.tag == _o("annotation"):
                visual = True
            if el is not region:
                pieces.append(el.tail or "")
            pieces.append(el.text or "")
            stack.extend(reversed(list(el)))
        text = normalize(" ".join(pieces))
        if text or visual:
            count += 1
            first = first or text or "non-text visual content"
    return count, first


def _excerpt(text: str, limit: int = 80) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def read_odt(data: bytes, name: str, result) -> None:
    from .readers import NOT_CHECKED

    def error(kind: str, message: str, excerpt: str = "") -> None:
        result.findings.append(Finding(ERROR, kind, f"{name}: {message}", source=name,
                                       actual=_excerpt(excerpt) if excerpt else ""))

    def note(message: str) -> None:
        result.findings.append(Finding(NOTE, "Document note", f"{name}: {message}", source=name))

    def uncovered(message: str) -> None:
        result.findings.append(Finding(NOTE, NOT_CHECKED, f"{name}: {message}", source=name))

    try:
        preflight(data)
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            budget = XMLBudget(zf)
            content, styles_root, objects = _read_package(zf, budget)
    except zipfile.BadZipFile:
        error("Unreadable input", "is not a valid .odt file. It may be damaged, or an older .sxw or "
              ".doc file renamed to .odt.")
        return
    except ResourceLimit:
        raise
    except OdtProblem as exc:
        error("Unreadable input", f"could not be read as an OpenDocument text: {exc}.")
        return
    except (ET.ParseError, ValueError, RuntimeError, NotImplementedError, EOFError, KeyError) as exc:
        error("Unreadable input", f"could not be read as an OpenDocument text ({type(exc).__name__}: {exc}).")
        return

    body = content.find(_o("body"))
    texts = body.findall(_o("text")) if body is not None else []
    if body is None or len(texts) != 1 or len(body) != 1:
        error("Unreadable input", "is not a text document (its body has no single office:text). "
              "Spreadsheets and presentations are not supported.")
        return
    office_text = texts[0]
    if office_text.get(_t("global")) == "true":
        error("Linked subdocument", "is a master document whose chapters are stored in separate linked "
              "files. Export it as one ordinary .odt (File > Export) and check that copy.")
        return

    roots = [styles_root, content]
    styles = _Styles(roots, _font_faces(roots))
    extractor = _Extractor(styles, _outline_numbered(styles_root), objects)
    extractor.blocks(office_text, "")
    counts = extractor.counts
    hf_count, hf_text = _header_footer(styles_root)

    tracked = counts.get("tracked") or counts.get("tracked_marks")
    if tracked:
        error("Tracked changes", f"contains {tracked} tracked change(s). The visible text "
              "depends on whether changes are accepted, so this file cannot pass. Use Edit > Track "
              "Changes > Manage > Accept All (or Reject All), save a copy, and check that copy.")
    if counts.get("textbox"):
        error("Unsupported content", f"contains {counts['textbox']} text frame(s) or shape(s) with text; "
              "their text is not part of the checked reading order.")
    if counts.get("linked"):
        error("Linked subdocument", f"contains {counts['linked']} section(s) or table(s) linked to another "
              "file. Their text is stored elsewhere and was not checked, so this file cannot pass. Remove "
              "the link (Format > Sections > Remove/Link off), save a copy, and check that copy.")
    if counts.get("math"):
        error("Unsupported content", f"contains {counts['math']} equation(s); equation text is not extracted.")
    if extractor.note_problems:
        problems = list(dict.fromkeys(extractor.note_problems))
        error("Native footnotes/endnotes", f"{'; '.join(problems[:3])}"
              f"{f' (and {len(problems) - 3} more)' if len(problems) > 3 else ''}. The note text cannot be "
              "read as the word processor would show it, so this file cannot pass.")
    if counts.get("image"):
        uncovered(f"contains {counts['image']} picture(s), drawing(s), chart(s) or embedded object(s); they "
                  "are not checked, including any text inside them.")
    if hf_count:
        uncovered(f"has {hf_count} header/footer region(s) containing text or visual content "
                  f"(e.g. \"{_excerpt(hf_text, 50)}\"); headers and footers are not checked.")
    if counts.get("comment"):
        uncovered(f"contains {counts['comment']} comment(s); comments are not part of the checked text.")
    if counts.get("controls"):
        uncovered(f"contains {counts['controls']} form control(s); they are not checked.")
    if counts.get("field"):
        note(f"contains {counts['field']} field(s) (e.g. dates, cross-references, page numbers). The field "
             "text as last saved is what gets compared.")
    if counts.get("index"):
        note(f"contains {counts['index']} generated index(es) or table(s) of contents. They are compared "
             "as last saved (update them before checking).")
    footnotes, endnotes = extractor.note_counts["footnote"], extractor.note_counts["endnote"]
    if footnotes or endnotes:
        found = " and ".join(f"{n} {kind}{'s' if n != 1 else ''}" for n, kind in
                             ((footnotes, "footnote"), (endnotes, "endnote")) if n)
        note(f"contains {found}. Each note's text is compared right after the paragraph that refers to it "
             "(shown as \"[footnote text]\" or \"[endnote text]\"), and its place in the paragraph is "
             "shown as \"[footnote]\" or \"[endnote]\". Note numbers are not compared.")
    if extractor.unrecognized:
        found = ", ".join(f"{qname} {position}" + (f" ({count} times)" if count > 1 else "")
                          + (", contains text" if has_text else "")
                          for (qname, position), (count, has_text) in sorted(extractor.unrecognized.items()))
        uncovered(f"contains content that the checker does not recognise, so it was not compared: {found}. "
                  "Save the file again as an ordinary .odt; if this note remains, check that content by eye.")
    if extractor.symbol_fonts:
        uncovered(f"uses symbol font(s) ({', '.join(sorted(extractor.symbol_fonts))}) for some text. Text in "
                  "a symbol font is compared as the letters stored in the file, not as the symbols a reader sees.")
    if extractor.hidden:
        error("Hidden text", f"contains {len(extractor.hidden)} piece(s) of hidden text (hidden paragraphs, "
              "sections or characters, or hidden-text fields). Hidden text is not visible to readers, so "
              "this file cannot pass. Remove or unhide it and check again.", extractor.hidden[0])
    if extractor.numbered:
        error("Automatic numbering", f"has {len(extractor.numbered)} paragraph(s) with automatic list or "
              "heading numbering (or bullets). The generated numbers/bullets are not stored as text and "
              "would not be compared. Convert the numbering to plain text (or remove it) and check again.",
              extractor.numbered[0])
    if counts.get("ruby"):
        note(f"contains {counts['ruby']} phonetic guide(s) (ruby); only the base text is read.")
    if extractor.tables:
        note(f"contains {extractor.tables} table(s). Table text is included in reading order: row by row, "
             "cell by cell from left to right, each cell paragraph as a paragraph.")

    missed = _omitted(office_text, extractor)
    if missed:
        unknown = sorted({qname for qname, _ in extractor.unrecognized})
        error("Omitted text", f"{len(missed)} piece(s) of text are stored in parts of the document that the "
              "checker does not read"
              f"{' (unrecognised elements: ' + ', '.join(unknown) + ')' if unknown else ''}. "
              "This text would not be compared.", normalize(" ".join(missed)))
    result.paragraphs = extractor.paragraphs


def _omitted(root: ET.Element, extractor: _Extractor) -> list[str]:
    """Text in the document that was neither read nor deliberately left out."""
    missed: list[str] = []
    stack = [root]
    while stack:
        el = stack.pop()
        if id(el) in extractor.excluded:
            continue
        if normalize(el.text or "") and (id(el), "text") not in extractor.consumed:
            missed.append(el.text)
        for child in el:
            if normalize(child.tail or "") and (id(child), "tail") not in extractor.consumed:
                missed.append(child.tail)
            stack.append(child)
    return missed


def _read_package(zf: zipfile.ZipFile, budget):
    names = budget.names
    if "mimetype" not in names:
        raise OdtProblem("it has no mimetype file, so it is not an OpenDocument file")
    info = zf.getinfo("mimetype")
    if info.file_size > 100:
        raise OdtProblem("its mimetype file is not an OpenDocument text mimetype")
    mimetype = zf.read(info).strip()
    if mimetype in OTHER_MIMETYPES:
        raise OdtProblem(OTHER_MIMETYPES[mimetype].replace("is ", "it is ", 1))
    if mimetype != MIMETYPE:
        raise OdtProblem(f"its mimetype is {mimetype.decode('ascii', 'replace')!r}, not an OpenDocument text")
    manifest = budget.parse(zf, "META-INF/manifest.xml")
    if manifest is None or manifest.tag != "{%s}manifest" % MANIFEST:
        raise OdtProblem("its manifest (META-INF/manifest.xml) is missing or invalid")
    objects = {}
    for entry in manifest.findall("{%s}file-entry" % MANIFEST):
        if entry.find("{%s}encryption-data" % MANIFEST) is not None:
            raise OdtProblem("it is password-protected (encrypted). Save a copy without a password and "
                             "check that copy")
        path = entry.get("{%s}full-path" % MANIFEST, "")
        if path.endswith("/") and path != "/":
            objects[path.rstrip("/")] = entry.get("{%s}media-type" % MANIFEST, "")
    content = budget.parse(zf, "content.xml")
    if content is None or content.tag != _o("document-content"):
        raise OdtProblem("its content.xml is missing or invalid")
    styles_root = budget.parse(zf, "styles.xml")
    if styles_root is not None and styles_root.tag != _o("document-styles"):
        raise OdtProblem("its styles.xml is invalid")
    return content, styles_root, objects
