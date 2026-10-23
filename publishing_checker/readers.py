"""Read .txt and .docx files into lists of normalized paragraphs.

Readers never modify their input. Every problem is returned as a Finding:
an ERROR means the text could not be read completely and faithfully, so the
overall check can never PASS.
"""

from __future__ import annotations

import codecs
import io
import os
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

from .docx_limits import preflight, XMLBudget, MAX_RELATIONSHIPS
from . import opc
from .limits import (ResourceLimit, bounded_read, check_paragraphs, MAX_FILE_BYTES,
                     MAX_TEXT_BYTES, MAX_CHARS, MAX_LINES)

from .findings import ERROR, NOTE, Finding, Paragraph
from .normalize import normalize

SUPPORTED_EXTENSIONS = (".txt", ".docx")
# Finding kind for content that is present in a file but outside what the
# check compares (pictures, headers/footers, comments, symbol fonts). Any such
# finding turns a PASS into "PASS (LIMITED COVERAGE)".
NOT_CHECKED = "Not checked"
TXT_BREAK_MODES = ("blank_line", "each_line")

# Refuse to unpack suspiciously large XML parts (protects against zip bombs).

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
STRICT_W = "http://purl.oclc.org/ooxml/wordprocessingml/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _w(tag: str) -> str:
    return "{%s}%s" % (W, tag)


@dataclass
class ReadResult:
    path: str
    display_name: str
    paragraphs: list[Paragraph] | None  # None when the file could not be read
    findings: list[Finding] = field(default_factory=list)
    sha256: str = ""   # fingerprint of exactly the bytes that were parsed ("" if not read)
    size: int = -1


def fingerprint(path: str) -> str:
    """SHA-256 of a file's current contents, or "" if it cannot be read."""
    try:
        return bounded_read(path, collect=False)[1]
    except (OSError, ResourceLimit):
        return ""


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
        # Read once: the fingerprint describes exactly the bytes that are parsed.
        data, result.sha256, result.size = bounded_read(
            path, MAX_TEXT_BYTES if ext == ".txt" else MAX_FILE_BYTES)
        if ext == ".txt":
            _read_txt(data, display_name, txt_breaks, result)
        else:
            _read_docx(data, display_name, result)
        if result.paragraphs is not None:
            check_paragraphs(result.paragraphs)
    except ResourceLimit as exc:
        result.paragraphs = None
        fail(str(exc))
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

def _read_txt(data: bytes, name: str, breaks: str, result: ReadResult) -> None:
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
    if len(text) > MAX_CHARS or text.count("\n") + text.count("\r") > MAX_LINES:
        raise ResourceLimit("Text exceeds the character or line safety limit.")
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
    if not hasattr(zf, "_safety_budget"):
        zf._safety_budget = XMLBudget(zf)
    return zf._safety_budget.parse(zf, name)


def _main_part_name(zf: zipfile.ZipFile) -> str:
    return opc.main_part(lambda name: _read_zip_xml(zf, name))


def _on(value: str | None) -> bool:
    """OOXML on/off attribute value (absent attribute = off)."""
    return value is not None and value.lower() in ("1", "true", "on")


def _relationships(zf: zipfile.ZipFile, part: str) -> list[ET.Element]:
    """The relationships of a package part ([] if it has none)."""
    folder = posixpath.dirname(part)
    budget = zf._safety_budget
    if part in budget.relationships:
        return budget.relationships[part]
    rels = _read_zip_xml(zf, posixpath.join(folder, "_rels", posixpath.basename(part) + ".rels"))
    result = opc.relationships(rels)
    if len(result) > MAX_RELATIONSHIPS:
        raise ResourceLimit("Too many document relationships.")
    budget.relationships[part] = result
    return result


def _target(part: str, rel: ET.Element) -> str:
    return opc.target(part, rel)


def _load_styles(zf: zipfile.ZipFile, part: str) -> tuple[ET.Element | None, str | None]:
    """Find the styles part through the document's relationships.

    Returns (styles root or None, problem or None). No styles relationship
    means the document has no styles part. A referenced part that is missing,
    external or unreadable is a problem (never silently ignored).
    """
    folder = posixpath.dirname(part)
    rels_name = posixpath.join(folder, "_rels", posixpath.basename(part) + ".rels")
    try:
        rels = _relationships(zf, part)
    except ResourceLimit:
        raise
    except Exception as exc:
        return None, f"its relationship list {rels_name} cannot be read ({exc})"
    targets = [rel for rel in rels if rel.get("Type") == opc.OFFICE_REL + "styles"]
    if not targets:
        stray = posixpath.join(folder, "styles.xml")
        if stray in zf.namelist():
            return None, (f"it contains {stray} but the document does not reference it, so it is "
                          "unclear whether Word would apply those styles")
        return None, None
    if len(targets) > 1:
        return None, "it references more than one styles part"
    rel = targets[0]
    if rel.get("TargetMode") == "External":
        return None, f"its styles are stored outside the file ({rel.get('Target', '')})"
    name = _target(part, rel)
    try:
        styles = _read_zip_xml(zf, name)
    except ResourceLimit:
        raise
    except Exception as exc:
        return None, f"its styles part {name} cannot be read ({exc})"
    if styles is None:
        return None, f"its styles part {name} is referenced but missing"
    if styles.tag != _w("styles"):
        return None, "its styles part has an unsupported root"
    return styles, None


def _header_footer_text(zf: zipfile.ZipFile, part: str) -> tuple[int, str, bool]:
    """(header/footer parts containing text, first such text, any part unreadable).

    Headers and footers are not checked; this only lets the report say so
    when they contain text."""
    count, first, unreadable = 0, "", False
    try:
        rels = _relationships(zf, part)
    except ResourceLimit:
        raise
    except Exception:
        return 0, "", True
    seen = set()
    for rel in rels:
        kind = rel.get("Type", "")
        if kind not in (opc.OFFICE_REL + "header", opc.OFFICE_REL + "footer"):
            continue
        if rel.get("TargetMode") == "External":
            unreadable = True
            continue
        try:
            target = _target(part, rel)
            if target in seen:
                continue
            seen.add(target)
            root = _read_zip_xml(zf, target)
        except ResourceLimit:
            raise
        except Exception:
            root = None
        if root is None:
            unreadable = True
            continue
        if root.tag != _w("hdr" if kind.endswith("/header") else "ftr"):
            unreadable = True
            continue
        text = _literal_text(root)
        visual = any(_local(e) in {"drawing", "pict", "object", "txbxContent", "sym", "ruby",
                                  "subDoc", "contentPart", "altChunk", "oMath", "oMathPara"}
                     or (not e.tag.startswith("{" + W + "}") and not e.tag.startswith("{" + MC + "}"))
                     for e in root.iter())
        if text or visual:
            count += 1
            first = first or text or "non-text visual content"
    return count, first, unreadable


def _literal_text(root: ET.Element) -> str:
    """Suppress only recognized furniture fields; all others need review."""
    if not _furniture_fields_only(root):
        return "unsupported or malformed header/footer field content"
    in_simple = {id(t) for f in root.iter(_w("fldSimple")) for t in f.iter(_w("t"))}
    fields: list[bool] = []   # one entry per open complex field (True once past "separate")
    out = []
    for el in root.iter():
        if el.tag == _w("fldChar"):
            kind = el.get(_w("fldCharType"))
            if kind == "begin":
                fields.append(False)
            elif kind == "separate" and fields:
                fields[-1] = True
            elif kind == "end" and fields:
                fields.pop()
        elif el.tag == _w("t") and not fields and id(el) not in in_simple:
            out.append(el.text or "")
    return normalize(" ".join(out))


def _furniture_fields_only(root: ET.Element) -> bool:
    """Default-deny field instructions. Never evaluate or fetch field content.

    Only PAGE/NUMPAGES/SECTIONPAGES and Heading 1-9 STYLEREF running heads
    are furniture. Nested fields, unknown switches and malformed structures
    remain explicitly unchecked, even if no cached text is present.
    """
    allowed = re.compile(r'(?:PAGE|NUMPAGES|SECTIONPAGES|STYLEREF\s+"Heading [1-9]")'
                         r'(?:\s+\\\*\s+MERGEFORMAT)?', re.IGNORECASE)
    simple_depth = 0
    complex_code = None
    separated = False
    code = []
    stack = [(root, False)]
    while stack:
        el, closing = stack.pop()
        if closing:
            if el.tag == _w("fldSimple"):
                simple_depth -= 1
            continue
        stack.append((el, True))
        stack.extend((child, False) for child in reversed(el))
        if el.tag == _w("fldSimple"):
            if simple_depth or complex_code is not None or not allowed.fullmatch(el.get(_w("instr"), "").strip()):
                return False
            simple_depth += 1
        elif el.tag == _w("fldChar"):
            if simple_depth:
                return False
            kind = el.get(_w("fldCharType"))
            if kind == "begin" and complex_code is None:
                complex_code, separated, code = True, False, []
            elif kind == "separate" and complex_code is not None and not separated:
                if not allowed.fullmatch("".join(code).strip()):
                    return False
                separated = True
            elif kind == "end" and complex_code is not None and separated:
                complex_code = None
            else:
                return False
        elif el.tag == _w("instrText"):
            if simple_depth or complex_code is None or separated:
                return False
            code.append(el.text or "")
        elif el.tag == _w("t") and complex_code is not None and not separated:
            return False
    return complex_code is None


SYMBOL_FONTS = {"symbol", "wingdings", "wingdings 2", "wingdings 3", "webdings", "zapf dingbats",
                "marlett", "mt extra"}


def _symbol_fonts(rfonts: ET.Element | None) -> set[str]:
    """Symbol font names set by one <w:rFonts> element."""
    found = set()
    if rfonts is not None:
        for attr in ("ascii", "hAnsi", "cs", "eastAsia"):
            name = rfonts.get(_w(attr))
            if name and name.strip().lower() in SYMBOL_FONTS:
                found.add(name.strip())
    return found


class _StyleInfo:
    """Resolve whether style inheritance hides text or adds automatic numbering.

    Precedence (lowest to highest): document defaults, paragraph style chain,
    character style chain, direct run formatting. Paragraphs without pStyle
    (or with an unknown one) use the default paragraph style; runs without
    rStyle use the default character style; basedOn chains are followed to
    the end (with loop protection). Hidden text is conservative: vanish is a
    "toggle" property in styles, so ANY style level switching it on counts as
    possibly hidden unless the run itself sets vanish explicitly.
    """

    def __init__(self, styles: ET.Element | None):
        self.by_type: dict[str, dict[str, ET.Element]] = {}
        self.default: dict[str, str] = {}
        self.defaults_hidden = False
        self.defaults_numbered = False
        self.defaults_fonts: set[str] = set()
        self.table_style_risk = False
        self.records = {}
        self.resolved = {}
        if styles is None:
            return
        dd = styles.find(_w("docDefaults"))
        if dd is not None:
            self.defaults_fonts = _symbol_fonts(dd.find(f"{_w('rPrDefault')}/{_w('rPr')}/{_w('rFonts')}"))
            v = dd.find(f"{_w('rPrDefault')}/{_w('rPr')}/{_w('vanish')}")
            self.defaults_hidden = v is not None and _is_true(v)
            n = dd.find(f"{_w('pPrDefault')}/{_w('pPr')}/{_w('numPr')}/{_w('numId')}")
            self.defaults_numbered = n is not None and n.get(_w("val"), "0") != "0"
        entries = styles.findall(_w("style"))
        if len(entries) > 1024:
            raise ResourceLimit("Too many Word styles.")
        for st in entries:
            if sum(1 for _ in st.iter()) > 4096:
                raise ResourceLimit("A Word style exceeds the complexity limit.")
            sid = st.get(_w("styleId"))
            kind = st.get(_w("type"), "paragraph")
            if not sid:
                continue
            if sid in self.by_type.setdefault(kind, {}):
                raise ValueError("Duplicate Word style identity.")
            self.by_type[kind][sid] = st
            based = st.find(_w("basedOn"))
            v = st.find(f"{_w('rPr')}/{_w('vanish')}")
            n = st.find(f"{_w('pPr')}/{_w('numPr')}/{_w('numId')}")
            self.records[kind, sid] = (based.get(_w("val")) if based is not None else None,
                v is not None and _is_true(v),
                n.get(_w("val"), "0") != "0" if n is not None else None,
                frozenset(_symbol_fonts(st.find(f"{_w('rPr')}/{_w('rFonts')}"))))
            if _on(st.get(_w("default"))):
                self.default.setdefault(kind, sid)
            if kind == "table":
                # Table styles (incl. conditional parts) can also hide or number text.
                for el in st.iter():
                    if (el.tag == _w("vanish") and _is_true(el)) or (
                            el.tag == _w("numId") and el.get(_w("val"), "0") != "0"):
                        self.table_style_risk = True

    def _resolve(self, kind, sid):
        if (kind, sid) not in self.records:
            sid = self.default.get(kind)
        key = (kind, sid)
        if key in self.resolved:
            return self.resolved[key]
        hidden, numbered, fonts, seen = False, None, set(), set()
        while sid and (kind, sid) in self.records and sid not in seen:
            if len(seen) >= 64:
                raise ResourceLimit("Style inheritance exceeds the safety limit.")
            seen.add(sid)
            sid, vanish, number, symbols = self.records[kind, sid]
            hidden |= vanish
            if numbered is None:
                numbered = number
            fonts.update(symbols)
        result = hidden, numbered, frozenset(fonts)
        self.resolved[key] = result
        return result

    def paragraph_hidden(self, pstyle):
        return self.defaults_hidden or self._resolve("paragraph", pstyle)[0]

    def character_hidden(self, rstyle):
        return self._resolve("character", rstyle)[0]

    def symbol_fonts(self, pstyle, rstyle):
        return self.defaults_fonts | self._resolve("paragraph", pstyle)[2] | self._resolve("character", rstyle)[2]

    def paragraph_numbered(self, pstyle):
        number = self._resolve("paragraph", pstyle)[1]
        return self.defaults_numbered if number is None else number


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
        self.symbol_fonts: set[str] = set()   # symbol fonts applying to runs that contain text
        self._pstyle: str | None = None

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
        direct_num = None
        if ppr is not None:
            ps = ppr.find(_w("pStyle"))
            pstyle = ps.get(_w("val")) if ps is not None else None
            direct_num = ppr.find(f"{_w('numPr')}/{_w('numId')}")
        if direct_num is not None:
            numbered = direct_num.get(_w("val"), "0") != "0"
        else:
            numbered = self.styles.paragraph_numbered(pstyle)
        parts: list[str] = []
        hidden: list[str] = []
        self._pstyle = pstyle
        self.inline(p, parts, hidden, self.styles.paragraph_hidden(pstyle))
        text = normalize("".join(parts))
        if hidden:
            self.hidden_excerpts.append(normalize("".join(hidden)))
        if numbered:  # even an empty numbered paragraph shows a generated number
            self.numbered_excerpts.append(text or "(empty paragraph)")
        if not text:
            return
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
        rpr = r.find(_w("rPr"))
        rs = rpr.find(_w("rStyle")) if rpr is not None else None
        rstyle = rs.get(_w("val")) if rs is not None else None
        direct = rpr.find(_w("vanish")) if rpr is not None else None
        if direct is not None:  # direct formatting sets the absolute state
            is_hidden = _is_true(direct)
        else:
            is_hidden = para_hidden or self.styles.character_hidden(rstyle)
        if any(normalize(t.text or "") for t in r.findall(_w("t"))):
            self.symbol_fonts |= _symbol_fonts(rpr.find(_w("rFonts")) if rpr is not None else None)
            self.symbol_fonts |= self.styles.symbol_fonts(self._pstyle, rstyle)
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


def _read_docx(data: bytes, name: str, result: ReadResult) -> None:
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
            zf._safety_budget = XMLBudget(zf)
            part = _main_part_name(zf)
            root = _read_zip_xml(zf, part)
            styles, styles_problem = _load_styles(zf, part)
            hf_count, hf_text, hf_unreadable = _header_footer_text(zf, part)
    except zipfile.BadZipFile:
        error("Unreadable input", "is not a valid .docx file. It may be damaged, password-protected, "
              "or an older .doc file renamed to .docx.")
        return
    except ResourceLimit:
        raise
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
    if root.tag != _w("document") or len(root.findall(_w("body"))) != 1:
        error("Unreadable input", "has an invalid or ambiguous Word document root/body.")
        return
    body = root.find(_w("body"))
    if body is None:
        error("Unreadable input", "has no document body.")
        return
    if styles_problem:
        error("Unreadable styles", f"{styles_problem}. Styles can hide text or add automatic numbering, "
              "so this file cannot pass.")

    # --- feature scan over the whole body: things the extractor cannot represent.
    # Word stores some content twice inside <mc:AlternateContent>: a modern
    # version (<mc:Choice>) and a compatibility copy (<mc:Fallback>). Fallback
    # copies are counted only for features the rest of the document lacks, so
    # one picture is not reported as two (and nothing is ever missed).
    fallback = {id(el) for fb in body.iter("{%s}Fallback" % MC) for el in fb.iter()}
    counts: dict[str, int] = {}
    fallback_counts: dict[str, int] = {}
    for el in body.iter():
        tag = el.tag if isinstance(el.tag, str) else ""
        key = None
        if tag.startswith("{%s}" % W):
            local = tag[len(W) + 2:]
            if local in TRACKED:
                key = "tracked"
            elif local == "txbxContent":
                key = "textbox"
            elif local in ("footnoteReference", "endnoteReference"):
                key = "notes"
            elif local == "sym":
                key = "sym"
            elif local in ("subDoc", "contentPart"):
                key = "linkedcontent"
            elif local == "altChunk":
                key = "altchunk"
            elif local in GENERATED_TEXT:
                key = "generated"
            elif local in ("drawing", "pict", "object"):
                key = "image"
            elif local == "commentReference":
                key = "comment"
            elif local in ("fldChar", "fldSimple"):
                key = "field"
        elif tag.startswith("{%s}" % M) and tag.endswith(("}oMath", "}oMathPara")):
            key = "math"
        if key:
            target = fallback_counts if id(el) in fallback else counts
            target[key] = target.get(key, 0) + 1
    for key, n in fallback_counts.items():
        counts.setdefault(key, n)

    if counts.get("tracked"):
        error("Tracked changes", f"contains {counts['tracked']} tracked-change (revision) mark(s). "
              "The visible text depends on whether changes are accepted, so this file cannot pass. "
              "In Word use Review > Accept/Reject all changes, save a copy, and check that copy. "
              "(Any differences listed below assume all changes were accepted.)")
    if counts.get("textbox"):
        error("Unsupported content", f"contains {counts['textbox']} text box(es) or shape(s) with text; "
              "their text is not part of the checked reading order.")
    if counts.get("notes"):
        error("Native footnotes/endnotes", f"contains {counts['notes']} native Word footnote/endnote "
              "reference(s) (inserted with References > Insert Footnote/Endnote). Their note text is "
              "stored outside the main text and is not compared in this version, so the check stops. "
              "Notes typed as ordinary paragraphs (for example a \"Notes\" section at the end of a "
              "chapter) are compared normally.")
    if counts.get("sym"):
        error("Unsupported content", f"contains {counts['sym']} inserted symbol character(s) "
              "(Insert > Symbol) whose text cannot be extracted reliably.")
    if counts.get("linkedcontent"):
        error("Unsupported content", "contains linked subdocument or content-part material that is not checked.")
    if counts.get("altchunk"):
        error("Unsupported content", "contains an embedded document (altChunk) that is not checked.")
    if counts.get("math"):
        error("Unsupported content", f"contains {counts['math']} equation(s); equation text is not extracted.")
    if counts.get("generated"):
        error("Unsupported content", "contains automatic page-number or date text that is not extracted.")
    if counts.get("image"):
        uncovered(f"contains {counts['image']} picture(s), drawing(s), chart(s) or embedded object(s); "
             "they are not checked, including any text inside them (e.g. SmartArt or chart labels).")
    if hf_count:
        uncovered(f"has {hf_count} header/footer part(s) containing text or visual content (e.g. \"{_excerpt(hf_text, 50)}\"); "
             "headers and footers are not checked.")
    elif hf_unreadable:
        uncovered("has header/footer parts that could not be inspected; headers and footers are not checked.")
    if counts.get("comment"):
        uncovered(f"contains {counts['comment']} comment(s); comments are not part of the checked text.")
    if counts.get("field"):
        note(f"contains {counts['field']} field(s) (e.g. cross-references, table of contents). "
             "The field result text last saved by Word is what gets compared.")

    extractor = _DocxExtractor(name, _StyleInfo(styles))
    extractor.blocks(body, "")
    if extractor.symbol_fonts:
        uncovered(f"uses symbol font(s) ({', '.join(sorted(extractor.symbol_fonts))}) for some text. Text in "
                  "a symbol font is compared as the letters stored in the file, not as the symbols a reader sees.")

    if extractor.hidden_excerpts:
        error("Hidden text", f"contains {len(extractor.hidden_excerpts)} paragraph(s) with hidden text "
              "(Font > Hidden). Hidden text is not visible to readers, so this file cannot pass. "
              "Remove or unhide it and check again.", extractor.hidden_excerpts[0])
    if extractor.numbered_excerpts:
        error("Automatic numbering", f"has {len(extractor.numbered_excerpts)} paragraph(s) with automatic "
              "list or heading numbering. The generated numbers/bullets are not stored as text and "
              "would not be compared. Convert the numbering to plain text (or remove it) and check again.",
              extractor.numbered_excerpts[0])
    if extractor.tables and extractor.styles.table_style_risk:
        error("Hidden text", "uses a table style that hides text or adds automatic numbering; table text "
              "may not be read as displayed, so this file cannot pass.")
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
