"""Read .txt and .docx files into lists of normalized paragraphs.

Readers never modify their input. Every problem is returned as a Finding:
an ERROR means the text could not be read completely and faithfully, so the
overall check can never PASS.
"""

from __future__ import annotations

import codecs
import os
import posixpath
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

from .findings import ERROR, NOTE, Finding, Paragraph
from .normalize import normalize

SUPPORTED_EXTENSIONS = (".txt", ".docx")
TXT_BREAK_MODES = ("blank_line", "each_line")

# Refuse to unpack suspiciously large XML parts (protects against zip bombs).
MAX_XML_BYTES = 200 * 1024 * 1024

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
STRICT_W = "http://purl.oclc.org/ooxml/wordprocessingml/main"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _w(tag: str) -> str:
    return "{%s}%s" % (W, tag)


@dataclass
class ReadResult:
    path: str
    display_name: str
    paragraphs: list[Paragraph] | None  # None when the file could not be read
    findings: list[Finding] = field(default_factory=list)


def read_document(path: str, display_name: str, txt_breaks: str = "blank_line") -> ReadResult:
    """Read a supported file. Unsupported or unreadable files give an ERROR."""
    result = ReadResult(path, display_name, None)
    ext = os.path.splitext(path)[1].lower()

    def fail(message: str) -> ReadResult:
        result.findings.append(Finding(ERROR, "Unreadable input", message, source=display_name))
        return result

    if ext not in SUPPORTED_EXTENSIONS:
        hint = ""
        if ext in (".doc", ".rtf", ".odt", ".pdf", ".pages", ".epub"):
            hint = " Open it in Word and use Save As > Word Document (.docx) or Plain Text (.txt, UTF-8)."
        return fail(f"{display_name}: unsupported file type '{ext or '(none)'}'. "
                    f"Version 1 reads only .txt (UTF-8) and .docx files.{hint}")
    if not os.path.exists(path):
        return fail(f"{display_name}: file not found ({path}).")
    if not os.path.isfile(path):
        return fail(f"{display_name}: this is not a file ({path}).")
    try:
        if ext == ".txt":
            _read_txt(path, display_name, txt_breaks, result)
        else:
            _read_docx(path, display_name, result)
    except OSError as exc:
        return fail(f"{display_name}: could not be opened ({exc.strerror or exc}).")
    except Exception as exc:  # e.g. corrupt compressed data: report, never crash or pass
        result.paragraphs = None
        return fail(f"{display_name}: could not be read ({type(exc).__name__}: {exc}).")
    if result.paragraphs is not None and not result.paragraphs:
        result.paragraphs = None
        return fail(f"{display_name}: contains no text.")
    return result


# --------------------------------------------------------------------- TXT --

def _read_txt(path: str, name: str, breaks: str, result: ReadResult) -> None:
    with open(path, "rb") as fh:
        data = fh.read()
    if data.startswith(codecs.BOM_UTF16_LE) or data.startswith(codecs.BOM_UTF16_BE):
        result.findings.append(Finding(ERROR, "Unreadable input",
            f"{name}: is saved as UTF-16 text. Save it again as UTF-8 text.", source=name))
        return
    if data.startswith(codecs.BOM_UTF8):
        data = data[len(codecs.BOM_UTF8):]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        result.findings.append(Finding(ERROR, "Unreadable input",
            f"{name}: is not valid UTF-8 text (first bad byte at position {exc.start}). "
            "Save it again as UTF-8 text.", source=name))
        return
    if "\x00" in text:
        result.findings.append(Finding(ERROR, "Unreadable input",
            f"{name}: contains NUL characters; it is probably not a plain UTF-8 text file.",
            source=name))
        return
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    paragraphs: list[Paragraph] = []
    pending: list[str] = []
    start_line = 0

    def flush() -> None:
        if pending:
            n = len(paragraphs) + 1
            where = f"line {start_line}" if len(pending) == 1 else f"lines {start_line}-{start_line + len(pending) - 1}"
            paragraphs.append(Paragraph(normalize(" ".join(pending)), f"paragraph {n} ({where})"))
            pending.clear()

    for number, line in enumerate(lines, start=1):
        if not normalize(line):
            flush()
            continue
        if breaks == "each_line":
            flush()
        if not pending:
            start_line = number
        pending.append(line)
    flush()
    result.paragraphs = paragraphs


# -------------------------------------------------------------------- DOCX --

# Revision (tracked change) markup. Any of these means the document shows
# different text depending on whether changes are accepted.
TRACKED = {
    "ins", "del", "moveFrom", "moveTo", "moveFromRangeStart", "moveFromRangeEnd",
    "moveToRangeStart", "moveToRangeEnd", "rPrChange", "pPrChange", "sectPrChange",
    "tblPrChange", "tblGridChange", "trPrChange", "tcPrChange", "tblPrExChange",
    "numberingChange", "cellIns", "cellDel", "cellMerge", "delText", "delInstrText",
    "customXmlInsRangeStart", "customXmlDelRangeStart",
    "customXmlMoveFromRangeStart", "customXmlMoveToRangeStart",
}
# Run children producing visible text that is not stored in <w:t>.
GENERATED_TEXT = {"pgNum", "dayShort", "dayLong", "monthShort", "monthLong", "yearShort", "yearLong"}
# Elements that carry no main-body text and are skipped on purpose.
BLOCK_SKIP = {"sectPr", "bookmarkStart", "bookmarkEnd", "proofErr", "permStart", "permEnd",
              "commentRangeStart", "commentRangeEnd", "moveFromRangeStart", "moveFromRangeEnd",
              "moveToRangeStart", "moveToRangeEnd", "customXmlPr", "sdtPr", "sdtEndPr",
              "tblPr", "tblGrid", "trPr", "tcPr", "tblPrEx", "pPr", "rPr"}
PARA_DESCEND = {"hyperlink", "smartTag", "fldSimple", "customXml", "dir", "bdo", "ins", "moveTo"}
PARA_SKIP_REVISION = {"del", "moveFrom"}
RUN_SKIP = {"rPr", "lastRenderedPageBreak", "fldChar", "instrText", "delInstrText",
            "commentReference", "annotationRef", "footnoteReference", "endnoteReference",
            "footnoteRef", "endnoteRef", "separator", "continuationSeparator", "drawing",
            "pict", "object", "sym", "ruby", "contentPart", "delText"}


def _is_true(elem: ET.Element) -> bool:
    val = elem.get(_w("val"))
    return val is None or val.lower() not in ("0", "false", "off", "none")


def _read_zip_xml(zf: zipfile.ZipFile, name: str) -> ET.Element | None:
    try:
        info = zf.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XML_BYTES:
        raise ValueError(f"part {name} is too large to check safely")
    return ET.fromstring(zf.read(info))


def _main_part_name(zf: zipfile.ZipFile) -> str:
    rels = _read_zip_xml(zf, "_rels/.rels")
    if rels is not None:
        for rel in rels.iter("{%s}Relationship" % REL_NS):
            if rel.get("Type", "").endswith("/officeDocument") and rel.get("TargetMode") != "External":
                return posixpath.normpath(rel.get("Target", "").lstrip("/"))
    return "word/document.xml"


class _StyleInfo:
    """Which styles hide text or add automatic numbering (following basedOn)."""

    def __init__(self, styles: ET.Element | None):
        self.hidden: set[str] = set()
        self.numbered: set[str] = set()
        if styles is None:
            return
        based: dict[str, str] = {}
        own_hidden: set[str] = set()
        own_num: dict[str, bool] = {}
        for st in styles.iter(_w("style")):
            sid = st.get(_w("styleId"))
            if not sid:
                continue
            b = st.find(_w("basedOn"))
            if b is not None and b.get(_w("val")):
                based[sid] = b.get(_w("val"))
            v = st.find(f"{_w('rPr')}/{_w('vanish')}")
            if v is not None and _is_true(v):
                own_hidden.add(sid)
            n = st.find(f"{_w('pPr')}/{_w('numPr')}/{_w('numId')}")
            if n is not None:
                own_num[sid] = n.get(_w("val"), "0") != "0"
        for sid in set(based) | own_hidden | set(own_num):
            seen, cur = set(), sid
            while cur and cur not in seen:
                seen.add(cur)
                if cur in own_hidden:
                    self.hidden.add(sid)
                if cur in own_num:
                    if own_num[cur]:
                        self.numbered.add(sid)
                    break
                cur = based.get(cur)


class _DocxExtractor:
    def __init__(self, name: str, styles: _StyleInfo):
        self.name = name
        self.styles = styles
        self.paragraphs: list[Paragraph] = []
        self.consumed: set[int] = set()   # id() of every <w:t> used
        self.tables = 0
        self.hidden_excerpts: list[str] = []
        self.numbered_excerpts: list[str] = []
        self.unknown: dict[str, int] = {}

    # Block level: body, table cells, content controls.
    def blocks(self, container: ET.Element, where: str) -> None:
        for child in container:
            tag = _local(child)
            if child.tag == _w("p"):
                self.paragraph(child, where)
            elif child.tag == _w("tbl"):
                self.table(child)
            elif child.tag == _w("sdt"):
                content = child.find(_w("sdtContent"))
                if content is not None:
                    self.blocks(content, where)
            elif child.tag in (_w("customXml"), _w("ins"), _w("moveTo")):
                self.blocks(child, where)
            elif child.tag.startswith("{%s}" % W) and (tag in BLOCK_SKIP or tag in TRACKED):
                continue
            else:
                self.unknown[tag] = self.unknown.get(tag, 0) + 1

    def table(self, tbl: ET.Element) -> None:
        self.tables += 1
        number = self.tables
        row_no = 0
        for row in self._rows(tbl):
            row_no += 1
            cell_no = 0
            for cell in self._cells(row):
                cell_no += 1
                self.blocks(cell, f"table {number}, row {row_no}, cell {cell_no}")

    def _rows(self, parent: ET.Element):
        for child in parent:
            if child.tag == _w("tr"):
                yield child
            elif child.tag in (_w("sdt"), _w("customXml"), _w("sdtContent"), _w("ins"), _w("moveTo")):
                yield from self._rows(child)

    def _cells(self, row: ET.Element):
        for child in row:
            if child.tag == _w("tc"):
                yield child
            elif child.tag in (_w("sdt"), _w("customXml"), _w("sdtContent"), _w("ins"), _w("moveTo")):
                yield from self._cells(child)

    def paragraph(self, p: ET.Element, where: str) -> None:
        ppr = p.find(_w("pPr"))
        pstyle = None
        numbered = False
        if ppr is not None:
            ps = ppr.find(_w("pStyle"))
            pstyle = ps.get(_w("val")) if ps is not None else None
            num = ppr.find(f"{_w('numPr')}/{_w('numId')}")
            if num is not None:
                numbered = num.get(_w("val"), "0") != "0"
            elif pstyle in self.styles.numbered:
                numbered = True
        parts: list[str] = []
        hidden: list[str] = []
        self.inline(p, parts, hidden, pstyle in self.styles.hidden)
        text = normalize("".join(parts))
        if hidden:
            self.hidden_excerpts.append(normalize("".join(hidden)))
        if not text:
            return
        if numbered:
            self.numbered_excerpts.append(text)
        n = len(self.paragraphs) + 1
        loc = f"paragraph {n}" + (f" ({where})" if where else "")
        self.paragraphs.append(Paragraph(text, loc))

    def inline(self, parent: ET.Element, parts: list[str], hidden: list[str], para_hidden: bool) -> None:
        for child in parent:
            tag = _local(child)
            if child.tag == _w("r"):
                self.run(child, parts, hidden, para_hidden)
            elif child.tag == _w("sdt"):
                content = child.find(_w("sdtContent"))
                if content is not None:
                    self.inline(content, parts, hidden, para_hidden)
            elif child.tag.startswith("{%s}" % W) and tag in PARA_DESCEND:
                self.inline(child, parts, hidden, para_hidden)
            elif child.tag.startswith("{%s}" % W) and (tag in BLOCK_SKIP or tag in TRACKED
                                                      or tag in PARA_SKIP_REVISION):
                continue
            else:
                self.unknown[tag] = self.unknown.get(tag, 0) + 1

    def run(self, r: ET.Element, parts: list[str], hidden: list[str], para_hidden: bool) -> None:
        is_hidden = para_hidden
        rpr = r.find(_w("rPr"))
        if rpr is not None:
            v = rpr.find(_w("vanish"))
            rs = rpr.find(_w("rStyle"))
            if v is not None:
                is_hidden = _is_true(v)
            elif rs is not None and rs.get(_w("val")) in self.styles.hidden:
                is_hidden = True
        out = hidden if is_hidden else parts
        for child in r:
            tag = _local(child)
            if child.tag == _w("t"):
                self.consumed.add(id(child))
                out.append(child.text or "")
            elif child.tag in (_w("tab"), _w("ptab"), _w("br"), _w("cr")):
                out.append(" ")
            elif child.tag == _w("noBreakHyphen"):
                out.append("-")
            elif child.tag == _w("softHyphen"):
                continue
            elif child.tag.startswith("{%s}" % W) and (tag in RUN_SKIP or tag in GENERATED_TEXT):
                continue  # reported by the feature scan where it matters
            else:
                self.unknown[tag] = self.unknown.get(tag, 0) + 1


def _local(elem: ET.Element) -> str:
    tag = elem.tag if isinstance(elem.tag, str) else ""
    return tag.rsplit("}", 1)[-1]


def _excerpt(text: str, limit: int = 80) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _read_docx(path: str, name: str, result: ReadResult) -> None:
    def error(kind: str, message: str, excerpt: str = "") -> None:
        result.findings.append(Finding(ERROR, kind, f"{name}: {message}", source=name,
                                       actual=_excerpt(excerpt) if excerpt else ""))

    def note(message: str) -> None:
        result.findings.append(Finding(NOTE, "Document note", f"{name}: {message}", source=name))

    try:
        with zipfile.ZipFile(path) as zf:
            part = _main_part_name(zf)
            root = _read_zip_xml(zf, part)
            styles = _read_zip_xml(zf, posixpath.join(posixpath.dirname(part), "styles.xml"))
    except zipfile.BadZipFile:
        error("Unreadable input", "is not a valid .docx file. It may be damaged, password-protected, "
              "or an older .doc file renamed to .docx.")
        return
    except (ET.ParseError, ValueError, RuntimeError, NotImplementedError, EOFError) as exc:
        error("Unreadable input", f"could not be read as a Word document ({exc}).")
        return
    if root is None:
        error("Unreadable input", "does not contain a Word document body (word/document.xml).")
        return
    if root.tag.startswith("{%s}" % STRICT_W):
        error("Unsupported document", "uses the 'Strict Open XML' format, which version 1 does not read. "
              "Save it from Word as a normal Word Document (.docx).")
        return
    body = root.find(_w("body"))
    if body is None:
        error("Unreadable input", "has no document body.")
        return

    # --- feature scan over the whole body: things the extractor cannot represent.
    counts: dict[str, int] = {}
    for el in body.iter():
        tag = el.tag if isinstance(el.tag, str) else ""
        if tag.startswith("{%s}" % W):
            local = tag[len(W) + 2:]
            if local in TRACKED:
                counts["tracked"] = counts.get("tracked", 0) + 1
            elif local == "txbxContent":
                counts["textbox"] = counts.get("textbox", 0) + 1
            elif local in ("footnoteReference", "endnoteReference"):
                counts["notes"] = counts.get("notes", 0) + 1
            elif local == "sym":
                counts["sym"] = counts.get("sym", 0) + 1
            elif local == "altChunk":
                counts["altchunk"] = counts.get("altchunk", 0) + 1
            elif local in GENERATED_TEXT:
                counts["generated"] = counts.get("generated", 0) + 1
            elif local in ("drawing", "pict", "object"):
                counts["image"] = counts.get("image", 0) + 1
            elif local == "commentReference":
                counts["comment"] = counts.get("comment", 0) + 1
            elif local in ("fldChar", "fldSimple"):
                counts["field"] = counts.get("field", 0) + 1
        elif tag.startswith("{%s}" % M) and tag.endswith(("}oMath", "}oMathPara")):
            counts["math"] = counts.get("math", 0) + 1

    if counts.get("tracked"):
        error("Tracked changes", f"contains {counts['tracked']} tracked-change (revision) mark(s). "
              "The visible text depends on whether changes are accepted, so this file cannot pass. "
              "In Word use Review > Accept/Reject all changes, save a copy, and check that copy. "
              "(Any differences listed below assume all changes were accepted.)")
    if counts.get("textbox"):
        error("Unsupported content", f"contains {counts['textbox']} text box(es) or shape(s) with text; "
              "their text is not part of the checked reading order.")
    if counts.get("notes"):
        error("Unsupported content", f"contains {counts['notes']} footnote/endnote reference(s); "
              "footnote and endnote text is not checked in version 1.")
    if counts.get("sym"):
        error("Unsupported content", f"contains {counts['sym']} inserted symbol character(s) "
              "(Insert > Symbol) whose text cannot be extracted reliably.")
    if counts.get("altchunk"):
        error("Unsupported content", "contains an embedded document (altChunk) that is not checked.")
    if counts.get("math"):
        error("Unsupported content", f"contains {counts['math']} equation(s); equation text is not extracted.")
    if counts.get("generated"):
        error("Unsupported content", "contains automatic page-number or date text that is not extracted.")
    if counts.get("image"):
        note(f"contains {counts['image']} picture/drawing/object(s); images are not checked.")
    if counts.get("comment"):
        note(f"contains {counts['comment']} comment(s); comments are not part of the checked text.")
    if counts.get("field"):
        note(f"contains {counts['field']} field(s) (e.g. cross-references, table of contents). "
             "The field result text last saved by Word is what gets compared.")

    extractor = _DocxExtractor(name, _StyleInfo(styles))
    extractor.blocks(body, "")

    if extractor.hidden_excerpts:
        error("Hidden text", f"contains {len(extractor.hidden_excerpts)} paragraph(s) with hidden text "
              "(Font > Hidden). Hidden text is not visible to readers, so this file cannot pass. "
              "Remove or unhide it and check again.", extractor.hidden_excerpts[0])
    if extractor.numbered_excerpts:
        error("Automatic numbering", f"has {len(extractor.numbered_excerpts)} paragraph(s) with automatic "
              "list or heading numbering. The generated numbers/bullets are not stored as text and "
              "would not be compared. Convert the numbering to plain text (or remove it) and check again.",
              extractor.numbered_excerpts[0])
    if extractor.tables:
        note(f"contains {extractor.tables} table(s). Table text is included in reading order: "
             "row by row, cell by cell from left to right, each cell paragraph as a paragraph.")

    # Backstop: any <w:t> text the extractor did not use is reported.
    # Text-box text is already reported above, so it is excluded here.
    in_textboxes = {id(t) for box in body.iter(_w("txbxContent")) for t in box.iter(_w("t"))}
    missed = [t.text for t in body.iter(_w("t"))
              if id(t) not in extractor.consumed and id(t) not in in_textboxes and normalize(t.text or "")]
    if missed:
        unknown = sorted(extractor.unknown)
        error("Omitted text", f"{len(missed)} piece(s) of text are stored in parts of the document that "
              "version 1 does not read"
              f"{' (unrecognized Word elements: ' + ', '.join(unknown) + ')' if unknown else ''}. "
              "This text would not be compared.", normalize(" ".join(missed)))
    result.paragraphs = extractor.paragraphs
