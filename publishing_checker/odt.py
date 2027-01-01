"""Read an OpenDocument text file (.odt, as saved by LibreOffice Writer) into paragraphs.

Version 1.8.0. The same rules as the Word reader apply: the file is only read,
every limit is enforced before work is done, anything that cannot be read
completely is an ERROR, and content that is present but not compared is named
(NOT_CHECKED), which turns a PASS into PASS (LIMITED COVERAGE).

Every element of the document body is read, skipped because it holds no
visible text, or reported. A final backstop turns any text that was not read
(and not already reported) into an "Omitted text" ERROR, so an element this
reader does not know can never hide text from the comparison.

Footnotes and endnotes are compared exactly like Word's native notes
(notes.py): a marker at the reference, and the note text after the paragraph.
So an .odt manuscript can be checked against Word chapter files.
"""

from __future__ import annotations

import io
import zipfile
from xml.etree import ElementTree as ET

from .docx_limits import XMLBudget, preflight
from .findings import ERROR, NOTE, Finding, Paragraph
from .limits import ResourceLimit
from .normalize import normalize
from . import notes as note_text

MIMETYPE = b"application/vnd.oasis.opendocument.text"
FORMULA = "application/vnd.oasis.opendocument.formula"
MASTER_MIMETYPE = b"application/vnd.oasis.opendocument.text-master"
NS = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
    "draw": "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0",
    "dr3d": "urn:oasis:names:tc:opendocument:xmlns:dr3d:1.0",
    "manifest": "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0",
    "loext": "urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0",
}
_PREFIX = {uri: p for p, uri in NS.items()}


def q(name: str) -> str:
    prefix, local = name.split(":")
    return "{%s}%s" % (NS[prefix], local)


def _qs(*names: str) -> set[str]:
    return {q(n) for n in names}


GRAPHIC_NS = (NS["draw"], NS["dr3d"])
HIDING = ("none", "condition")
# Elements that mark a place or carry settings and hold no visible text. If one
# ever holds text anyway, the backstop reports it.
MARKERS = _qs(*(f"text:{n}" for n in (
    "bookmark", "bookmark-start", "bookmark-end", "reference-mark", "reference-mark-start",
    "reference-mark-end", "toc-mark", "toc-mark-start", "toc-mark-end", "alphabetical-index-mark",
    "alphabetical-index-mark-start", "alphabetical-index-mark-end", "user-index-mark",
    "user-index-mark-start", "user-index-mark-end", "soft-page-break")), "office:annotation-end",
    "office:event-listeners")
DECLARATIONS = _qs("text:sequence-decls", "text:variable-decls", "text:user-field-decls",
                   "text:dde-connection-decls", "text:alphabetical-index-auto-mark-file",
                   "table:calculation-settings", "table:content-validations", "table:label-ranges",
                   "table:named-expressions", "table:database-ranges", "table:data-pilot-tables",
                   "table:consolidation", "table:dde-links")
TRACKED = _qs("text:change", "text:change-start", "text:change-end")
# Fields: the element's text is the value last shown by LibreOffice.
FIELDS = _qs(*(f"text:{n}" for n in (
    "date", "time", "page-number", "page-continuation", "page-count", "paragraph-count", "word-count",
    "character-count", "table-count", "image-count", "object-count", "author-name", "author-initials",
    "chapter", "file-name", "template-name", "sheet-name", "variable-get", "variable-set", "variable-input",
    "user-field-get", "user-field-input", "sequence", "expression", "text-input", "drop-down", "placeholder",
    "page-variable-get", "initial-creator", "creation-date", "creation-time", "description", "user-defined",
    "print-time", "print-date", "printed-by", "title", "subject", "keywords", "editing-cycles",
    "editing-duration", "modification-time", "modification-date", "creator", "sequence-ref",
    "bookmark-ref", "reference-ref", "note-ref", "bibliography-mark", "meta-field", "sender-firstname",
    "sender-lastname", "sender-initials", "sender-title", "sender-position", "sender-email",
    "sender-phone-private", "sender-fax", "sender-company", "sender-phone-work", "sender-street",
    "sender-city", "sender-postal-code", "sender-country", "sender-state-or-province",
    "database-display", "database-name", "database-row-number", "table-formula")))
INDEXES = _qs(*(f"text:{n}" for n in (
    "table-of-content", "illustration-index", "table-index", "object-index", "user-index",
    "alphabetical-index", "bibliography")))
HEADER_FOOTER = _qs("style:header", "style:footer", "style:header-left", "style:footer-left",
                    "style:header-first", "style:footer-first")


class OdtProblem(ValueError):
    """The file cannot be read as an OpenDocument text (becomes an ERROR finding)."""


def _qname(el: ET.Element) -> str:
    tag = el.tag if isinstance(el.tag, str) else "?"
    if tag.startswith("{"):
        uri, local = tag[1:].split("}", 1)
        return f"{_PREFIX.get(uri, uri)}:{local}"
    return tag


def _has_text(el: ET.Element) -> bool:
    return any(normalize(t) for t in el.itertext())


def _excerpt(el: ET.Element) -> str:
    return normalize(" ".join(el.itertext()))[:80]


class _Styles:
    """Which paragraph and text styles hide their text (text:display)."""

    def __init__(self, content: ET.Element, styles: ET.Element | None):
        self.auto: dict = {}
        self.common: dict = {}
        self.defaults: dict = {}
        self.numbered_levels: set[int] = set()
        sources = [(content, self.auto, ("office:automatic-styles",))]
        if styles is not None:
            sources.append((styles, self.common, ("office:styles",)))
        for root, table, containers in sources:
            for container in (c for name in containers for c in root.findall(q(name))):
                for st in container:
                    props = st.find(q("style:text-properties"))
                    display = props.get(q("text:display")) if props is not None else None
                    family = st.get(q("style:family"))
                    listed = st.get(q("style:list-style-name"))
                    if st.tag == q("style:style"):
                        maps = [m.get(q("style:apply-style-name")) for m in st.findall(q("style:map"))]
                        table[(family, st.get(q("style:name")))] = (st.get(q("style:parent-style-name")),
                                                                    display, listed, maps)
                    elif st.tag == q("style:default-style"):
                        self.defaults[family] = (None, display, listed, [])
        outline = styles.find(f"{q('office:styles')}/{q('text:outline-style')}") if styles is not None else None
        for level in (outline if outline is not None else ()):
            if level.get(q("style:num-format")) or level.get(q("text:bullet-char")):
                try:
                    self.numbered_levels.add(int(level.get(q("text:level"), "0")))
                except ValueError:
                    pass

    def display(self, family: str, name: str | None) -> bool | None:
        """True if the style hides text, False if it shows it, None if it does not say."""
        display = self._inherited(family, name, 1)
        return None if display is None else display in HIDING

    def numbered(self, name: str | None) -> bool:
        """The paragraph style (or a parent) attaches a list style: numbers or bullets are generated."""
        return bool(self._inherited("paragraph", name, 2))

    def variants(self, name: str | None) -> list:
        """A paragraph style and every style its conditions (style:map) can switch to."""
        names = [name]
        for entry in self._chain("paragraph", name):
            names += entry[3]
        return names

    def _chain(self, family: str, name: str | None) -> list:
        chain, entry = [], self.auto.get((family, name)) or self.common.get((family, name))
        while entry is not None and len(chain) < 50:   # parent chains are short; this also stops a loop
            chain.append(entry)
            entry = self.common.get((family, entry[0]))
        return chain + ([self.defaults[family]] if family in self.defaults else [])

    def _inherited(self, family: str, name: str | None, field: int):
        return next((e[field] for e in self._chain(family, name) if e[field] is not None), None)


class _OdtExtractor:
    def __init__(self, styles: _Styles, objects: dict[str, str]):
        from .readers import _NoteRef, _with_note_marks   # here: readers imports this module
        self.NoteRef, self.with_marks = _NoteRef, _with_note_marks
        self.styles = styles
        self.objects = objects   # embedded object folder -> its media type (from the package manifest)
        self.paragraphs: list[Paragraph] = []
        self.consumed: set[tuple[int, str]] = set()   # (id(element), "text" or "tail") used
        self.accounted: set[int] = set()   # elements whose whole content is read or reported elsewhere
        self.counts: dict[str, int] = {}
        self.hidden_excerpts: list[str] = []
        self.numbered_excerpts: list[str] = []
        self.unrecognized: dict[tuple[str, str], list] = {}
        self.note_counts = {kind: 0 for kind in note_text.KINDS}
        self.note_problems: list[str] = []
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

    def graphic(self, el: ET.Element) -> None:
        """A frame, drawing or shape: its text is not in the reading order."""
        self.accounted.add(id(el))
        hrefs = [o.get("{http://www.w3.org/1999/xlink}href", "") for o in el.iter(q("draw:object"))]
        if any(self.objects.get(h.removeprefix("./").rstrip("/")) == FORMULA for h in hrefs):
            self.count("math")
        elif any(_has_text(p) for p in el.iter() if p.tag in (q("text:p"), q("text:h"))):
            self.count("textbox")
        else:
            self.count("image")

    def hide(self, el: ET.Element) -> None:
        self.accounted.add(id(el))
        if _has_text(el):
            self.hidden_excerpts.append(_excerpt(el))

    # Block level: the body, sections, list items, table cells, note bodies, indexes.
    def blocks(self, container: ET.Element, where: str, position: str) -> None:
        for child in container:
            self.block(child, where, position)

    def block(self, el: ET.Element, where: str, position: str) -> None:
        tag = el.tag
        if tag in (q("text:p"), q("text:h")):
            self.paragraph(el, where, numbered=False)
        elif tag == q("text:list"):
            for item in el:
                if item.tag in (q("text:list-item"), q("text:list-header")):
                    for child in item:
                        if child.tag in (q("text:p"), q("text:h")):
                            self.paragraph(child, where, numbered=item.tag == q("text:list-item"))
                        elif child.tag == q("text:number"):
                            self.accounted.add(id(child))   # the generated number (reported below)
                        else:
                            self.block(child, where, "in a list")
                else:
                    self.unrecognised(item, "in a list")
        elif tag == q("text:numbered-paragraph"):
            for child in el:
                if child.tag in (q("text:p"), q("text:h")):
                    self.paragraph(child, where, numbered=True)
                elif child.tag == q("text:number"):
                    self.accounted.add(id(child))
                else:
                    self.unrecognised(child, "in a numbered paragraph")
        elif tag == q("text:section"):
            if el.get(q("text:display")) in HIDING:
                self.hide(el)
            elif el.find(q("text:section-source")) is not None or el.find(q("office:dde-source")) is not None:
                self.accounted.add(id(el))
                self.count("linked")
            else:
                self.blocks(el, where, "in a section")
        elif tag == q("table:table"):
            self.table(el)
        elif tag in INDEXES:
            self.count("index")
            for child in el:
                if child.tag == q("text:index-body"):
                    self.index_body(child, where)
                else:
                    self.accounted.add(id(child))   # the index's settings and entry templates
        elif tag == q("text:index-title"):
            self.index_body(el, where)
        elif tag == q("text:tracked-changes"):
            self.accounted.add(id(el))   # deleted text is kept here; it is not shown
            self.count("tracked", len(el))
        elif tag in TRACKED:
            self.count("tracked")
        elif tag == q("office:annotation"):
            self.accounted.add(id(el))
            self.count("comment")
        elif tag in MARKERS or tag in DECLARATIONS or (tag == q("office:forms") and not len(el)):
            pass
        elif tag.startswith(tuple("{%s}" % ns for ns in GRAPHIC_NS)):
            self.graphic(el)
        else:
            self.unrecognised(el, position)

    def index_body(self, el: ET.Element, where: str) -> None:
        for child in el:
            if child.tag == q("text:index-title"):
                self.index_body(child, where)
            else:
                self.block(child, where, "in an index")

    def table(self, tbl: ET.Element) -> None:
        self.tables += 1
        number, rows = self.tables, [0]
        if tbl.get(q("table:display")) == "false":
            self.hide(tbl)
            return

        def repeated(el: ET.Element, attr: str) -> bool:
            value = el.get(q(attr), "1")
            if value == "1":
                return False
            self.accounted.add(id(el))
            if _has_text(el) or not value.isdigit():
                self.count("repeated")
            return True

        def row_container(container: ET.Element) -> None:
            for child in container:
                tag = child.tag
                if tag == q("table:table-row"):
                    rows[0] += 1
                    if not repeated(child, "table:number-rows-repeated"):
                        row(child, rows[0])
                elif tag in _qs("table:table-header-rows", "table:table-rows", "table:table-row-group"):
                    row_container(child)
                elif tag in _qs("table:table-column", "table:table-columns", "table:table-header-columns",
                                "table:table-column-group", "text:soft-page-break"):
                    pass
                elif tag == q("table:table-source"):
                    self.accounted.add(id(child))
                    self.count("linked")
                else:
                    self.unrecognised(child, "in a table")

        def cell(child: ET.Element, row_no: int, cells: list) -> None:
            cells[0] += 1
            if not repeated(child, "table:number-columns-repeated"):
                self.blocks(child, f"table {number}, row {row_no}, cell {cells[0]}", "in a table cell")

        def row(tr: ET.Element, row_no: int) -> None:
            cells = [0]
            for child in tr:
                if child.tag == q("table:table-cell"):
                    cell(child, row_no, cells)
                elif child.tag == q("table:covered-table-cell"):
                    cells[0] += 1
                    self.hide(child)   # merged away: anything in it is not shown
                else:
                    self.unrecognised(child, "in a table row")

        row_container(tbl)

    def paragraph(self, p: ET.Element, where: str, numbered: bool) -> None:
        if p.tag == q("text:h") and p.get(q("text:is-list-header")) != "true":
            try:
                level = int(p.get(q("text:outline-level"), "1"))
            except ValueError:
                level = 1
            numbered = numbered or level in self.styles.numbered_levels
        styles = [v for a in ("text:style-name", "text:cond-style-name") for v in self.styles.variants(p.get(q(a)))]
        numbered = numbered or any(c.tag == q("text:number") for c in p) or any(map(self.styles.numbered, styles))
        hidden_style = any(self.styles.display("paragraph", s) for s in styles)
        parts: list = []
        hidden: list = []
        pending: list = []
        self.inline(p, parts, hidden, hidden_style, pending)
        refs = [x for x in parts if isinstance(x, self.NoteRef)]
        text = self.with_marks(parts)
        if hidden:
            self.hidden_excerpts.append(normalize("".join(x for x in hidden if isinstance(x, str)))
                                        or "(a hidden note reference)")
        if numbered:
            self.numbered_excerpts.append(note_text.display(text) or "(empty paragraph)")
        if self.in_note:
            if refs:
                self.note_problems.append(f"has a {refs[0].kind} inside a {self.in_note}")
            if text:
                self.note_paragraphs.append(text)
            return
        if not text:
            return
        self.body_count += 1
        n = self.body_count
        self.paragraphs.append(Paragraph(text, f"paragraph {n}" + (f" ({where})" if where else "")))
        for kind, body in pending:
            self.note(kind, body, n)

    def note(self, kind: str, body: ET.Element, n: int) -> None:
        self.note_counts[kind] += 1
        where = f"{kind} to paragraph {n}"
        self.in_note, self.note_paragraphs = kind, []
        try:
            self.blocks(body, where, "in a note")
        finally:
            self.in_note = None
        texts, self.note_paragraphs = self.note_paragraphs or [""], []
        for i, text in enumerate(texts):
            loc = where + (f", part {i + 1} of {len(texts)}" if len(texts) > 1 else "")
            self.paragraphs.append(Paragraph(note_text.prefix(kind, i > 0) + text, loc))

    def inline(self, el: ET.Element, out: list, hidden: list, is_hidden: bool, pending: list) -> None:
        target = hidden if is_hidden else out
        if el.text:
            target.append(el.text)
            self.consumed.add((id(el), "text"))
        for child in el:
            self.inline_child(child, out, hidden, is_hidden, pending)
            if child.tail:
                target.append(child.tail)
                self.consumed.add((id(child), "tail"))

    def inline_child(self, el: ET.Element, out: list, hidden: list, is_hidden: bool, pending: list) -> None:
        tag = el.tag
        target = hidden if is_hidden else out
        if el.get(q("text:display")) in HIDING:
            self.hide(el)
        elif tag == q("text:span"):
            own = self.styles.display("text", el.get(q("text:style-name")))
            self.inline(el, out, hidden, is_hidden if own is None else own, pending)
        elif tag in _qs("text:a", "text:meta", "loext:content-control"):
            self.inline(el, out, hidden, is_hidden, pending)
        elif tag in FIELDS:
            self.count("field")
            if not _has_text(el) and tag not in _qs("text:meta-field", "text:page-continuation"):
                self.count("empty_field")   # shown by LibreOffice, but no text is stored to compare
            self.inline(el, out, hidden, is_hidden, pending)
        elif tag == q("text:ruby"):
            for child in el:
                if child.tag == q("text:ruby-base"):
                    self.inline(child, out, hidden, is_hidden, pending)
                else:
                    self.accounted.add(id(child))
                    self.count("ruby")
        elif tag in (q("text:s"), q("text:tab"), q("text:line-break")):
            target.append(" ")
        elif tag == q("text:note"):
            kind = el.get(q("text:note-class"), "")
            body = el.find(q("text:note-body"))
            if kind not in note_text.KINDS or body is None:
                self.note_problems.append(f"has a note of an unknown kind ({kind or 'none'})" if body is not None
                                          else "has a note without its text")
            elif self.in_note:
                self.note_problems.append(f"has a {kind} inside a {self.in_note}")
            else:
                target.append(self.NoteRef(kind, None))
                if not is_hidden:
                    pending.append((kind, body))
            if pending and pending[-1][1] is body:
                # Read below, so the backstop still looks inside it; only the generated number is skipped.
                for child in el:
                    if child.tag == q("text:note-citation"):
                        self.accounted.add(id(child))
                    elif child is not body:
                        self.unrecognised(child, "in a note")
            else:
                self.accounted.add(id(el))   # reported above, or hidden
        elif tag in _qs("text:hidden-text", "text:conditional-text", "text:hidden-paragraph"):
            self.accounted.add(id(el))
            self.hidden_excerpts.append(normalize(el.get(q("text:string-value"), "") or
                                                  el.get(q("text:string-value-if-true"), "") or
                                                  " ".join(el.itertext()))[:80]
                                        or f"({_qname(el)})")
        elif tag == q("text:number"):
            self.accounted.add(id(el))   # generated number: the paragraph is reported as numbered
        elif tag == q("office:annotation"):
            self.accounted.add(id(el))
            self.count("comment")
        elif tag in TRACKED:
            self.count("tracked")
        elif tag in MARKERS:
            pass
        elif tag.startswith(tuple("{%s}" % ns for ns in GRAPHIC_NS)):
            self.graphic(el)
        else:
            self.unrecognised(el, "in a paragraph")

    def missed(self, el: ET.Element) -> list[str]:
        """Text in el that was neither read nor reported (the backstop)."""
        found = []
        if el.text and (id(el), "text") not in self.consumed and normalize(el.text):
            found.append(el.text)
        for child in el:
            if id(child) not in self.accounted:
                found += self.missed(child)
            if child.tail and (id(child), "tail") not in self.consumed and normalize(child.tail):
                found.append(child.tail)
        return found


def read_odt(data: bytes, name: str, result, headers_footers: bool = False) -> None:
    """Fill result.paragraphs (or add ERROR findings) for an .odt file's bytes."""
    from .readers import NOT_CHECKED

    def error(kind: str, message: str, excerpt: str = "") -> None:
        result.findings.append(Finding(ERROR, kind, f"{name}: {message}", source=name, actual=excerpt[:80]))

    def note(message: str) -> None:
        result.findings.append(Finding(NOTE, "Document note", f"{name}: {message}", source=name))

    def uncovered(message: str) -> None:
        result.findings.append(Finding(NOTE, NOT_CHECKED, f"{name}: {message}", source=name))

    try:
        preflight(data)
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            budget = XMLBudget(zf)
            text_el, content, styles, objects = _read_package(zf, budget)
    except zipfile.BadZipFile:
        error("Unreadable input", "is not a valid .odt file (not a ZIP package). It may be damaged.")
        return
    except ResourceLimit:
        raise
    except OdtProblem as exc:
        error("Unreadable input", f"could not be read as an OpenDocument text: {exc}.")
        return
    except (ET.ParseError, ValueError, RuntimeError, NotImplementedError, EOFError, KeyError) as exc:
        error("Unreadable input", f"could not be read as an OpenDocument text ({type(exc).__name__}: {exc}).")
        return

    extractor = _OdtExtractor(_Styles(content, styles), objects)
    extractor.blocks(text_el, "", "between paragraphs")
    counts = extractor.counts

    if counts.get("tracked"):
        error("Tracked changes", f"contains {counts['tracked']} tracked change(s). The visible text depends "
              "on whether changes are accepted, so this file cannot pass. In LibreOffice use Edit > Track "
              "Changes > Manage > Accept All, save a copy, and check that copy.")
    if counts.get("linked"):
        error("Linked content", f"contains {counts['linked']} linked section(s) or table(s) whose text comes "
              "from another file, so this file cannot pass. In LibreOffice use Edit > Links to External "
              "Files > Break Link, save a copy, and check that copy.")
    if counts.get("textbox"):
        error("Unsupported content", f"contains {counts['textbox']} frame(s), text box(es) or shape(s) with "
              "text (for example a picture caption); their text is not part of the checked reading order.")
    if counts.get("math"):
        error("Unsupported content", f"contains {counts['math']} formula(s) (LibreOffice Math); formula text "
              "is not extracted.")
    if counts.get("empty_field"):
        error("Unsupported content", f"contains {counts['empty_field']} field(s) with no stored text. "
              "LibreOffice shows a value there, but the file does not record it, so it cannot be compared. "
              "Open the file in LibreOffice, use Tools > Update > Update All, save it, and check again.")
    if counts.get("repeated"):
        error("Unsupported content", f"has {counts['repeated']} repeated table row(s) or cell(s) with text; "
              "repeated table content is not read.")
    if extractor.note_problems:
        problems = list(dict.fromkeys(extractor.note_problems))
        error("Native footnotes/endnotes", f"{'; '.join(problems[:3])}. The note text cannot be read as "
              "LibreOffice would show it, so this file cannot pass.")
    if extractor.hidden_excerpts:
        error("Hidden text", f"contains {len(extractor.hidden_excerpts)} piece(s) of hidden or conditional "
              "text (hidden paragraphs, hidden sections, hidden character formatting or conditional text). "
              "Hidden text is not visible to readers, so this file cannot pass. Remove or unhide it and "
              "check again.", extractor.hidden_excerpts[0])
    if extractor.numbered_excerpts:
        error("Automatic numbering", f"has {len(extractor.numbered_excerpts)} paragraph(s) with automatic "
              "list or heading numbering (or bullets). The generated numbers/bullets are not stored as text "
              "and would not be compared. Convert the numbering to plain text (or remove it) and check "
              "again.", extractor.numbered_excerpts[0])
    if counts.get("image"):
        uncovered(f"contains {counts['image']} picture(s), drawing(s), chart(s) or embedded object(s); they "
                  "are not checked, including any text inside them.")
    hf = [el for el in (styles.iter() if styles is not None else ()) if el.tag in HEADER_FOOTER
          and el.get(q("style:display")) != "false" and _written_content(el)]
    if headers_footers:   # compared by check.py against the manifest's approved list
        result.header_footer = _header_footer_paragraphs(styles)
    elif hf:
        uncovered(f"has {len(hf)} header/footer part(s) containing text or visual content (e.g. "
                  f"\"{_excerpt(hf[0])[:50]}\"); headers and footers are not checked.")
    if counts.get("comment"):
        uncovered(f"contains {counts['comment']} comment(s); comments are not part of the checked text.")
    if counts.get("ruby"):
        uncovered(f"has {counts['ruby']} ruby annotation(s) (pronunciation guides); their text is not "
                  "compared, the base text is.")
    if extractor.unrecognized:
        found = ", ".join(f"{qn} {position}" + (f" ({count} times)" if count > 1 else "")
                          + (", contains text" if has_text else "")
                          for (qn, position), (count, has_text) in sorted(extractor.unrecognized.items()))
        uncovered(f"contains OpenDocument content that the checker does not recognise, so it was not "
                  f"compared: {found}. Save the file again from LibreOffice Writer; if this note remains, "
                  "check that content by eye.")
    footnotes, endnotes = extractor.note_counts["footnote"], extractor.note_counts["endnote"]
    if footnotes or endnotes:
        found = " and ".join(f"{n} {kind}{'s' if n != 1 else ''}" for n, kind in
                             ((footnotes, "footnote"), (endnotes, "endnote")) if n)
        note(f"contains {found}. Each note's text is compared right after the paragraph that refers to it "
             "(shown as \"[footnote text]\" or \"[endnote text]\"), and its place in the paragraph is shown "
             "as \"[footnote]\" or \"[endnote]\". Note numbers are not compared.")
    if counts.get("field"):
        note(f"contains {counts['field']} field(s) (e.g. page numbers, dates, cross-references). The field "
             "text last saved by LibreOffice is what gets compared.")
    if counts.get("index"):
        note(f"contains {counts['index']} generated index(es) or table(s) of contents. The text last "
             "generated by LibreOffice is what gets compared.")
    if extractor.tables:
        note(f"contains {extractor.tables} table(s). Table text is included in reading order: row by row, "
             "cell by cell from left to right, each cell paragraph as a paragraph.")
    missed = extractor.missed(text_el)
    if missed:
        unknown = sorted({qn for qn, _ in extractor.unrecognized})
        error("Omitted text", f"{len(missed)} piece(s) of text are stored in parts of the document that the "
              "checker does not read"
              f"{' (unrecognised elements: ' + ', '.join(unknown) + ')' if unknown else ''}. "
              "This text would not be compared.", normalize(" ".join(missed)))
    result.paragraphs = extractor.paragraphs


PAGE_FIELDS = _qs("text:page-number", "text:page-count")
INLINE_TEXT = _qs("text:span", "text:a")
SPACES = _qs("text:s", "text:tab", "text:line-break")


def _header_footer_paragraphs(styles) -> list:
    """Each shown header/footer paragraph as (where, text), text None when it cannot be
    compared (a picture, frame, or a field other than page numbers)."""
    items = []
    resolver = _Styles(styles, styles)   # header styles live in styles.xml, automatic ones included
    for page in (styles.iter(q("style:master-page")) if styles is not None else ()):
        for part in page:
            if part.tag not in HEADER_FOOTER or part.get(q("style:display")) == "false":
                continue
            framed = {id(p) for f in part.iter() if f.tag.startswith(tuple("{%s}" % ns for ns in GRAPHIC_NS))
                      for p in f.iter() if p is not f}
            paras = [p for p in part.iter() if p.tag in (q("text:p"), q("text:h")) and id(p) not in framed]
            inside = {id(e) for p in paras for e in p.iter()}
            if any(e.tag.startswith(tuple("{%s}" % ns for ns in GRAPHIC_NS)) and id(e) not in inside
                   for e in part.iter()):   # a frame anchored to the page, not to a paragraph
                items.append((f"{part.tag.split('}')[1]} of page style \"{page.get(q('style:name'), '')}\", "
                              "a frame or drawing", None))
            for n, p in enumerate(paras, start=1):
                where = (f"{part.tag.split('}')[1]} of page style \"{page.get(q('style:name'), '')}\", "
                         f"paragraph {n}")
                text = _paragraph_hf_text(p, resolver)
                if text != "":
                    items.append((where, text))
    return items


def _paragraph_hf_text(p: ET.Element, resolver: _Styles) -> str | None:
    """The exact words of one header/footer paragraph, page-number fields left out; None if
    it holds anything else that is not plain text, or a style hides or numbers it (default-deny)."""
    names = [v for a in ("text:style-name", "text:cond-style-name") for v in resolver.variants(p.get(q(a)))]
    if any(resolver.display("paragraph", n) or resolver.numbered(n) for n in names):
        return None
    from .readers import PAGE_NUMBER   # here: readers imports this module
    out = [p.text or ""]

    def walk(el) -> bool:
        for c in el:
            if c.tag in INLINE_TEXT:
                if resolver.display("text", c.get(q("text:style-name"))):
                    return False
                out.append(c.text or "")
                if not walk(c):
                    return False
            elif c.tag in SPACES:
                out.append(" ")
            elif c.tag in PAGE_FIELDS:   # shows its saved text until updated: only a number is generated
                if len(c) or not PAGE_NUMBER.fullmatch((c.text or "").strip()):
                    return False
            elif c.tag not in MARKERS:
                return False
            out.append(c.tail or "")
        return True

    return normalize("".join(out)) if walk(p) else None


def _written_content(el: ET.Element) -> bool:
    """A header/footer holds typed text or a picture (page-number fields alone are generated)."""
    if el.tag.startswith(tuple("{%s}" % ns for ns in GRAPHIC_NS)):
        return True
    if el.tag in PAGE_FIELDS:
        return False
    if el.tag in FIELDS:
        return True   # e.g. the title: shown even when no text is stored
    return bool(normalize(el.text or "")) or any(
        _written_content(c) or normalize(c.tail or "") for c in el)


def _read_package(zf: zipfile.ZipFile, budget):
    names = budget.names
    if "mimetype" not in names or zf.getinfo("mimetype").file_size > 128:
        raise OdtProblem("it has no OpenDocument mimetype file")
    mimetype = zf.read("mimetype").strip()
    if mimetype == MASTER_MIMETYPE:
        raise OdtProblem("it is a master document, whose chapters are stored in other files. Open it in "
                         "LibreOffice, use File > Export to save it as one .odt, and check that file")
    if mimetype != MIMETYPE:
        raise OdtProblem("it is not an OpenDocument text document")
    manifest = budget.parse(zf, "META-INF/manifest.xml")
    if manifest is not None and manifest.find(f".//{q('manifest:encryption-data')}") is not None:
        raise OdtProblem("it is password-protected. Save a copy without a password and check that copy")
    objects = {e.get(q("manifest:full-path"), "").rstrip("/"): e.get(q("manifest:media-type"), "")
               for e in (manifest.iter(q("manifest:file-entry")) if manifest is not None else ())}
    content = budget.parse(zf, "content.xml")
    if content is None or content.tag != q("office:document-content"):
        raise OdtProblem("its main text (content.xml) is missing or invalid")
    bodies = content.findall(q("office:body"))
    texts = bodies[0].findall(q("office:text")) if len(bodies) == 1 else []
    if len(texts) != 1:
        raise OdtProblem("it has no text body, or more than one")
    if texts[0].get(q("text:global")) == "true":
        raise OdtProblem("it is a master document, whose chapters are stored in other files. Open it in "
                         "LibreOffice, use File > Export to save it as one .odt, and check that file")
    return texts[0], content, budget.parse(zf, "styles.xml"), objects
