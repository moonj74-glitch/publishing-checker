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
from . import notes as note_text

SUPPORTED_EXTENSIONS = (".txt", ".docx", ".odt", ".epub")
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
    left_out: list = field(default_factory=list)   # EPUB pages left out: (file name, paragraphs)
    # With headers_footers=True: each header/footer paragraph as (where, text or None), and
    # whether a header/footer part could not be read. None means it cannot be compared.
    header_footer: list = field(default_factory=list)
    header_footer_unreadable: bool = False


def fingerprint(path: str) -> str:
    """SHA-256 of a file's current contents, or "" if it cannot be read."""
    try:
        return bounded_read(path, collect=False)[1]
    except (OSError, ResourceLimit):
        return ""


def read_document(path: str, display_name: str, txt_breaks: str = "blank_line",
                  epub_leave_out=(), headers_footers: bool = False) -> ReadResult:
    """Read a supported file. Unsupported or unreadable files give an ERROR."""
    result = ReadResult(path, display_name, None)
    ext = os.path.splitext(path)[1].lower()

    def fail(message: str) -> ReadResult:
        result.findings.append(Finding(ERROR, "Unreadable input", message, source=display_name))
        return result

    if ext not in SUPPORTED_EXTENSIONS:
        hint = ""
        if ext in (".doc", ".rtf", ".pdf", ".pages", ".fodt", ".ott"):
            hint = " Open it in Word and use Save As > Word Document (.docx) or Plain Text (.txt, UTF-8)."
        return fail(f"{display_name}: unsupported file type '{ext or '(none)'}'. "
                    f"The checker reads .txt (UTF-8), .docx, .odt and .epub files.{hint}")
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
        elif ext == ".epub":
            from .epub import read_epub
            read_epub(data, display_name, result, epub_leave_out)
        elif ext == ".odt":
            from .odt import read_odt
            read_odt(data, display_name, result, headers_footers)
        else:
            _read_docx(data, display_name, result, headers_footers)
        if result.paragraphs is not None:
            check_paragraphs(result.paragraphs)
    except ResourceLimit as exc:
        result.paragraphs = None
        fail(f"{display_name}: {exc} The file is larger or more complex than the checker's safety "
             "limits allow, so it was not checked (see README, Security limits).")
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

# ---- Recognised content, by position (namespace-aware) ----------------------
# Every element in the main text is either extracted, skipped because it is
# listed below with a reason, or reported by name as unrecognised content
# (NOT_CHECKED), so no content can disappear silently. Elements from other
# namespaces never count as Word elements, even with names such as p, r or t.

# Harmless metadata: these never hold main-body text, so skipping them loses
# nothing. (Any <w:t> found inside them is still caught by the omitted-text check.)
METADATA_REASONS = {
    "pPr": "paragraph formatting",
    "rPr": "character formatting",
    "sectPr": "section page layout (header/footer text is inspected separately)",
    "tblPr": "table formatting",
    "tblGrid": "table column widths",
    "trPr": "table row formatting",
    "tblPrEx": "table formatting exceptions for a row",
    "tcPr": "table cell formatting",
    "sdtPr": "content-control settings (the displayed content is in sdtContent)",
    "sdtEndPr": "content-control end formatting",
    "customXmlPr": "custom XML tag settings",
    "smartTagPr": "smart tag settings",
    "fldData": "stored data of a field (its result text is compared)",
    "bookmarkStart": "invisible bookmark anchor",
    "bookmarkEnd": "invisible bookmark anchor",
    "commentRangeStart": "comment anchor (comments are reported separately)",
    "commentRangeEnd": "comment anchor (comments are reported separately)",
    "permStart": "editing-permission marker",
    "permEnd": "editing-permission marker",
    "proofErr": "spelling/grammar check mark",
    "lastRenderedPageBreak": "page-break position cached by Word",
    "fldChar": "field begin/separate/end marker (the field result is compared)",
    "instrText": "field code, not displayed (the field result is compared)",
    "annotationRef": "number mark used inside comments",
    "footnoteRef": "number mark used inside footnotes",
    "endnoteRef": "number mark used inside endnotes",
    "separator": "footnote separator line",
    "continuationSeparator": "footnote continuation line",
    "moveFromRangeStart": "tracked-move range (tracked changes are an ERROR)",
    "moveFromRangeEnd": "tracked-move range (tracked changes are an ERROR)",
    "moveToRangeStart": "tracked-move range (tracked changes are an ERROR)",
    "moveToRangeEnd": "tracked-move range (tracked changes are an ERROR)",
    "customXmlInsRangeStart": "tracked custom-XML range (tracked changes are an ERROR)",
    "customXmlInsRangeEnd": "tracked custom-XML range (tracked changes are an ERROR)",
    "customXmlDelRangeStart": "tracked custom-XML range (tracked changes are an ERROR)",
    "customXmlDelRangeEnd": "tracked custom-XML range (tracked changes are an ERROR)",
    "customXmlMoveFromRangeStart": "tracked custom-XML range (tracked changes are an ERROR)",
    "customXmlMoveFromRangeEnd": "tracked custom-XML range (tracked changes are an ERROR)",
    "customXmlMoveToRangeStart": "tracked custom-XML range (tracked changes are an ERROR)",
    "customXmlMoveToRangeEnd": "tracked custom-XML range (tracked changes are an ERROR)",
}
# Content the feature scan in _read_docx reports itself (as ERROR or NOT_CHECKED).
REPORTED_REASONS = {
    "del": "tracked deletion (ERROR)", "moveFrom": "tracked move (ERROR)",
    "delText": "deleted text of a tracked change (ERROR)",
    "delInstrText": "deleted field code of a tracked change (ERROR)",
    "altChunk": "embedded document (ERROR)", "subDoc": "linked subdocument (ERROR)",
    "sym": "inserted symbol (ERROR)", "footnoteReference": "native footnote (its text is compared)",
    "endnoteReference": "native endnote (its text is compared)", "commentReference": "comment (not checked)",
    "drawing": "picture or drawing (not checked)", "pict": "picture or drawing (not checked)",
    "object": "embedded object (not checked)", "contentPart": "ink or other content part (ERROR)",
    "ruby": "phonetic guide (its text is reported as omitted)",
    **{name: "automatic page-number or date text (ERROR)" for name in GENERATED_TEXT},
}
_RANGES = {n for n in METADATA_REASONS if n.endswith(("Start", "End")) or n == "proofErr"}
_q = {n: _w(n) for n in list(METADATA_REASONS) + list(REPORTED_REASONS) + [
    "p", "r", "t", "tbl", "tr", "tc", "sdt", "sdtContent", "customXml", "ins", "moveTo",
    "hyperlink", "smartTag", "fldSimple", "dir", "bdo", "tab", "ptab", "br", "cr", "noBreakHyphen",
    "softHyphen"]}
MATH = {"{%s}oMath" % M, "{%s}oMathPara" % M}           # equations (ERROR)
BLOCK_KNOWN = {_q[n] for n in _RANGES | {"sectPr", "del", "moveFrom", "altChunk", "subDoc"}} | MATH
INLINE_KNOWN = {_q[n] for n in _RANGES | {"pPr", "smartTagPr", "customXmlPr", "fldData", "del", "moveFrom",
                                         "subDoc"}} | MATH
INLINE_WRAPPERS = {_q[n] for n in ("hyperlink", "smartTag", "fldSimple", "customXml", "dir", "bdo", "ins", "moveTo")}
RUN_KNOWN = {_q[n] for n in ("rPr", "lastRenderedPageBreak", "fldChar", "instrText", "annotationRef",
                             "footnoteRef", "endnoteRef", "separator", "continuationSeparator",
                             "delText", "delInstrText", "sym", "footnoteReference", "endnoteReference",
                             "commentReference", "drawing", "pict", "object", "contentPart", "ruby",
                             *GENERATED_TEXT)}
GRID_KNOWN = {_q[n] for n in _RANGES | {"del", "moveFrom"}}   # inside tables and rows
GRAPHICS = {_q[n] for n in ("drawing", "pict", "object", "contentPart")}
NOTE_REFS = {_q["footnoteReference"]: "footnote", _q["endnoteReference"]: "endnote"}
NOTE_SPECIAL = {"separator", "continuationSeparator", "continuationNotice"}

PREFIXES = {W: "w", MC: "mc", M: "m",
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships": "r",
            "http://schemas.microsoft.com/office/word/2010/wordml": "w14",
            "http://schemas.microsoft.com/office/word/2012/wordml": "w15",
            "urn:schemas-microsoft-com:vml": "v",
            "http://schemas.openxmlformats.org/drawingml/2006/main": "a"}


def _qname(el: ET.Element) -> str:
    """Readable qualified name, e.g. "w:subDoc" or "{urn:example}note"."""
    tag = el.tag if isinstance(el.tag, str) else "(non-element node)"
    if tag.startswith("{"):
        ns, local = tag[1:].split("}", 1)
        prefix = PREFIXES.get(ns)
        return f"{prefix}:{local}" if prefix else f"{{{ns}}}{local}"
    return tag


def _local(elem: ET.Element) -> str:
    """Local name without namespace (only for checks that also test the namespace)."""
    tag = elem.tag if isinstance(elem.tag, str) else ""
    return tag.rsplit("}", 1)[-1]


def _has_text(el: ET.Element) -> bool:
    """True if the element contains any non-blank character data."""
    for sub in el.iter():
        if normalize(sub.text or "") or (sub is not el and normalize(sub.tail or "")):
            return True
    return False


def _is_graphic(el: ET.Element) -> bool:
    """A picture/drawing/object, or a run holding only those (Word's usual
    alternate-content forms, reported by the feature scan)."""
    if el.tag in GRAPHICS:
        return True
    return el.tag == _q["r"] and all(c.tag in GRAPHICS or c.tag in (_q["rPr"], _q["lastRenderedPageBreak"])
                                     for c in el)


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


HF_VISUAL = {"drawing", "pict", "object", "txbxContent", "sym", "ruby", "subDoc", "contentPart", "altChunk",
             "oMath", "oMathPara"}


# Tracked changes and hidden formatting: what a reader sees is uncertain, so not compared.
HF_UNSURE = {"ins", "del", "moveFrom", "moveTo", "vanish", "specVanish", "webHidden"}
PAGE_NUMBER = re.compile(r"[0-9]*|[ivxlcdm]+|[IVXLCDM]+")


def _is_visual(e: ET.Element) -> bool:
    return (_local(e) in HF_VISUAL
            or (not e.tag.startswith("{" + W + "}") and not e.tag.startswith("{" + MC + "}")))


def _header_footer_text(zf: zipfile.ZipFile, part: str) -> tuple[int, str, bool]:
    """(header/footer parts containing text, first such text, any part unreadable).

    Without an approved list, headers and footers are not checked; this only
    lets the report say so when they contain text."""
    count, first = 0, ""
    parts, unreadable = _header_footer_parts(zf, part)
    for _, root in parts:
        text = _literal_text(root)
        if text or any(_is_visual(e) for e in root.iter()):
            count += 1
            first = first or text or "non-text visual content"
    return count, first, unreadable


def _pstyle(p: ET.Element) -> str | None:
    pstyle = p.find(f"{_w('pPr')}/{_w('pStyle')}")
    return pstyle.get(_w("val")) if pstyle is not None else None


def _numbered(p: ET.Element, styles: "_StyleInfo") -> bool:
    """Word shows a number or bullet here, even when the paragraph has no words."""
    number = p.find(f"{_w('pPr')}/{_w('numPr')}/{_w('numId')}")
    return number.get(_w("val"), "0") != "0" if number is not None else bool(styles.paragraph_numbered(_pstyle(p)))


def _style_hides(p: ET.Element, styles: "_StyleInfo") -> bool:
    """A style hides some of these words."""
    return styles.paragraph_hidden(_pstyle(p)) or any(
        styles.character_hidden(s.get(_w("val")) if s is not None else None)
        for s in (r.find(f"{_w('rPr')}/{_w('rStyle')}") for r in p.iter(_w("r"))))


def _header_footer_paragraphs(zf: zipfile.ZipFile, part: str, styles: "_StyleInfo") -> tuple[list, bool]:
    """Each header/footer paragraph as (where, text), text None when it cannot be compared
    (a picture, text box, words a style hides or numbers, or a field other than page numbers and
    heading running heads)."""
    items = []
    parts, unreadable = _header_footer_parts(zf, part)
    for name, root in parts:
        boxed = {id(p) for box in root.iter(_w("txbxContent")) for p in box.iter(_w("p"))}
        tabled = {id(p) for table in root.iter(_w("tbl")) for p in table.iter(_w("p"))} if styles.table_style_risk else ()
        for n, p in enumerate((p for p in root.iter(_w("p")) if id(p) not in boxed), start=1):
            where = f"{'header' if root.tag == _w('hdr') else 'footer'} {name}, paragraph {n}"
            text = None if any(_is_visual(e) for e in p.iter()) else _paragraph_hf_text(p)
            if _numbered(p, styles) or (text and (id(p) in tabled or _style_hides(p, styles))):
                text = None
            if text != "":
                items.append((where, text))
    return items, unreadable


def _paragraph_hf_text(p: ET.Element) -> str | None:
    """The exact visible words of one header/footer paragraph; page-number and heading
    running-head fields are left out (generated). None if another field is present."""
    if not _furniture_fields_only(p) or any(_local(e) in HF_UNSURE for e in p.iter()):
        return None
    simple = {id(t): f.get(_w("instr"), "") for f in p.iter(_w("fldSimple")) for t in f.iter()}
    fields: list[list] = []   # per open field: [instruction text, past "separate"]
    out = []
    for el in p.iter():
        if el.tag == _w("fldChar"):
            kind = el.get(_w("fldCharType"))
            if kind == "begin":
                fields.append([""])
            elif kind == "end" and fields:
                fields.pop()
        elif el.tag == _w("instrText") and fields:
            fields[-1][0] += el.text or ""
        elif fields or id(el) in simple:   # (tab stops in w:pPr come first, so trimmed)
            # A page-number field shows its saved result until Word updates it: only a number
            # can be left out. (STYLEREF shows a heading, which the chapter check compares.)
            code = fields[-1][0] if fields else simple[id(el)]
            if (el.tag == _w("t") and not code.strip().upper().startswith("STYLEREF")
                    and not PAGE_NUMBER.fullmatch((el.text or "").strip())):
                return None
        elif el.tag == _w("t"):
            out.append(el.text or "")
        elif el.tag in (_w("tab"), _w("ptab"), _w("br"), _w("cr")):
            out.append(" ")
        elif el.tag == _w("noBreakHyphen"):
            out.append("-")   # as in the main text
    return normalize("".join(out))


def _header_footer_parts(zf: zipfile.ZipFile, part: str) -> tuple[list, bool]:
    """([(part name, root)] for each header/footer part, any part unreadable)."""
    found, unreadable = [], False
    try:
        rels = _relationships(zf, part)
    except ResourceLimit:
        raise
    except Exception:
        return [], True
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
        found.append((target, root))
    return found, unreadable


def _note_id(el: ET.Element) -> str | None:
    number = el.get(_w("id"), "")
    return str(int(number)) if re.fullmatch(r"[+-]?[0-9]{1,32}", number) else None


def _load_notes(zf: zipfile.ZipFile, part: str) -> dict:
    """The document's footnote and endnote parts.

    Returns {kind: (notes by number, problem)}. A document without a notes
    part has no notes ({}). A part that is referenced but missing, external,
    unreadable, ambiguous or malformed is a problem; it only matters (as an
    ERROR) if the main text refers to a note of that kind, because Word shows
    only notes that are referred to (Word files usually carry a notes part
    with just the separator lines even when there are no notes).
    """
    try:
        rels = _relationships(zf, part)
    except ResourceLimit:
        raise
    except Exception as exc:
        return {kind: (None, f"its relationship list cannot be read ({exc})") for kind in note_text.KINDS}
    found = {}
    for kind in note_text.KINDS:
        plural = kind + "s"
        targets = [rel for rel in rels if rel.get("Type") == opc.OFFICE_REL + plural]
        if not targets:
            found[kind] = ({}, None)
            continue
        if len(targets) > 1:
            found[kind] = (None, f"it references more than one {kind}s part")
            continue
        if targets[0].get("TargetMode") == "External":
            found[kind] = (None, f"its {kind} text is stored outside the file")
            continue
        try:
            name = _target(part, targets[0])
            root = _read_zip_xml(zf, name)
        except ResourceLimit:
            raise
        except Exception as exc:
            found[kind] = (None, f"its {kind}s part cannot be read ({exc})")
            continue
        if root is None:
            found[kind] = (None, f"its {kind}s part {name} is referenced but missing")
            continue
        if root.tag != _w(plural):
            found[kind] = (None, f"its {kind}s part has an unsupported root")
            continue
        by_number, problem = {}, None
        for child in root:
            if child.tag != _w(kind):
                continue   # never displayed: Word shows only notes that are referred to
            number = _note_id(child)
            if number is None:
                problem = f"its {kind}s part has a {kind} without a valid number"
                break
            if number in by_number:
                problem = f"its {kind}s part has two {kind}s numbered {number}"
                break
            by_number[number] = child
        found[kind] = (None, problem) if problem else (by_number, None)
    return found


def _field_text(root: ET.Element, counts: dict):
    """Treat instrText outside the instruction portion of a field as ordinary text."""
    instructions = []
    in_code = 0  # A nested field result can itself be part of an outer instruction.
    for el in root.iter():
        if el.tag == _q["fldChar"]:
            kind = el.get(_w("fldCharType"))
            if kind == "begin":
                instructions.append(True)
                in_code += 1
            elif kind == "separate" and instructions and instructions[-1]:
                instructions[-1] = False
                in_code -= 1
            elif kind == "end" and instructions:
                in_code -= instructions.pop()
        elif el.tag in NOTE_REFS and in_code:
            counts["note_in_code"] = 1
        elif el.tag == _q["instrText"] and not (instructions and instructions[-1]):
            el.tag = _q["t"]  # in-memory tree only; ordinary extraction and omission checks apply
        yield el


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


@dataclass(frozen=True)
class _NoteRef:
    kind: str           # "footnote" or "endnote"
    number: str | None  # w:id of the note


class _DocxExtractor:
    def __init__(self, name: str, styles: _StyleInfo, notes: dict | None = None):
        self.name = name
        self.styles = styles
        self.paragraphs: list[Paragraph] = []
        self.consumed: set[int] = set()   # id() of every <w:t> used
        self.tables = 0
        self.hidden_excerpts: list[str] = []
        self.numbered_excerpts: list[str] = []
        self.unrecognized: dict[tuple[str, str], list] = {}   # (name, position) -> [count, has text]
        self.symbol_fonts: set[str] = set()   # symbol fonts applying to runs that contain text
        self._pstyle: str | None = None
        self.notes = notes or {}
        self.note_counts = {kind: 0 for kind in note_text.KINDS}
        self.note_problems: list[str] = []
        self.used_notes: set[tuple[str, str]] = set()
        self.in_note: str | None = None   # kind of the note being read, if any
        self.note_paragraphs: list[str] = []
        self.body_count = 0

    def unrecognised(self, el: ET.Element, position: str) -> None:
        entry = self.unrecognized.setdefault((_qname(el), position), [0, False])
        entry[0] += 1
        entry[1] = entry[1] or _has_text(el)

    def content_control(self, sdt: ET.Element, position: str, handle) -> None:
        for child in sdt:
            if child.tag == _q["sdtContent"]:
                handle(child)
            elif child.tag not in (_q["sdtPr"], _q["sdtEndPr"]):
                self.unrecognised(child, f"in a content control {position}")

    def alternate(self, ac: ET.Element, position: str) -> None:
        """<mc:AlternateContent>: Word's modern version (Choice) plus a
        compatibility copy (Fallback). Pictures/drawings in it are reported by
        the feature scan (each once); anything else is unrecognised."""
        for branch in ac:
            if branch.tag not in ("{%s}Choice" % MC, "{%s}Fallback" % MC):
                self.unrecognised(branch, f"in alternate content {position}")
                continue
            for item in branch:
                if not _is_graphic(item):
                    self.unrecognised(item, f"in alternate content {position}")

    # Block level: body, table cells, content controls, wrappers.
    def blocks(self, container: ET.Element, where: str, position: str = "between paragraphs") -> None:
        for child in container:
            self.block(child, where, position)

    def block(self, el: ET.Element, where: str, position: str) -> None:
        tag = el.tag
        if tag == _q["p"]:
            self.paragraph(el, where)
        elif tag == _q["tbl"]:
            self.table(el)
        elif tag == _q["sdt"]:
            self.content_control(el, position, lambda c: self.blocks(c, where, position))
        elif tag == _q["customXml"]:
            for child in el:
                if child.tag != _q["customXmlPr"]:
                    self.block(child, where, position)
        elif tag in (_q["ins"], _q["moveTo"]):
            self.blocks(el, where, position)
        elif tag in BLOCK_KNOWN:
            pass
        elif tag == "{%s}AlternateContent" % MC:
            self.alternate(el, position)
        else:
            self.unrecognised(el, position)

    def table(self, tbl: ET.Element) -> None:
        self.tables += 1
        number, rows = self.tables, [0]

        def row_container(container: ET.Element, metadata: tuple) -> None:
            for child in container:
                tag = child.tag
                if tag in metadata:
                    continue
                if tag == _q["tr"]:
                    rows[0] += 1
                    self.row(child, number, rows[0])
                elif tag == _q["sdt"]:
                    self.content_control(child, "in a table", lambda c: row_container(c, ()))
                elif tag == _q["customXml"]:
                    row_container(child, (_q["customXmlPr"],))
                elif tag in (_q["ins"], _q["moveTo"]):
                    row_container(child, ())
                elif tag in GRID_KNOWN:
                    pass
                elif tag == "{%s}AlternateContent" % MC:
                    self.alternate(child, "in a table")
                else:
                    self.unrecognised(child, "in a table")
        row_container(tbl, (_q["tblPr"], _q["tblGrid"]))

    def row(self, tr: ET.Element, number: int, row_no: int) -> None:
        cells = [0]
        hidden = tr.find(f"{_w('trPr')}/{_w('hidden')}")
        if hidden is not None and _is_true(hidden) and _has_text(tr):
            self.hidden_excerpts.append(f"table {number}, row {row_no}")

        def cell_container(container: ET.Element, metadata: tuple) -> None:
            for child in container:
                tag = child.tag
                if tag in metadata:
                    continue
                if tag == _q["tc"]:
                    cells[0] += 1
                    where = f"table {number}, row {row_no}, cell {cells[0]}"
                    merge = child.find(f"{_w('tcPr')}/{_w('vMerge')}")
                    if merge is not None and merge.get(_w("val"), "continue") == "continue":
                        if _has_text(child) or any(e.tag in NOTE_REFS for e in child.iter()):
                            self.hidden_excerpts.append(where + " (vertically merged continuation)")
                    for item in child:
                        if item.tag != _q["tcPr"]:
                            self.block(item, where, "in a table cell")
                elif tag == _q["sdt"]:
                    self.content_control(child, "in a table row", lambda c: cell_container(c, ()))
                elif tag == _q["customXml"]:
                    cell_container(child, (_q["customXmlPr"],))
                elif tag in (_q["ins"], _q["moveTo"]):
                    cell_container(child, ())
                elif tag in GRID_KNOWN:
                    pass
                elif tag == "{%s}AlternateContent" % MC:
                    self.alternate(child, "in a table row")
                else:
                    self.unrecognised(child, "in a table row")
        cell_container(tr, (_q["trPr"], _q["tblPrEx"]))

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
        parts: list = []    # text, plus _NoteRef where a note is referred to
        hidden: list = []
        self._pstyle = pstyle
        self.inline(p, parts, hidden, self.styles.paragraph_hidden(pstyle))
        refs = [x for x in parts if isinstance(x, _NoteRef)]
        text = _with_note_marks(parts)
        if hidden:
            self.hidden_excerpts.append(normalize("".join(x for x in hidden if isinstance(x, str)))
                                        or "(a hidden note reference)")
        if numbered:  # even an empty numbered paragraph shows a generated number
            self.numbered_excerpts.append(note_text.display(text) or "(empty paragraph)")
        if self.in_note:
            if refs:
                self.note_problems.append(f"has a {refs[0].kind} reference inside a {self.in_note}")
            if text:
                self.note_paragraphs.append(text)
            return
        if not text:
            return
        self.body_count += 1
        n = self.body_count
        loc = f"paragraph {n}" + (f" ({where})" if where else "")
        self.paragraphs.append(Paragraph(text, loc))
        for ref in refs:
            self.note(ref, n)

    def note(self, ref: "_NoteRef", n: int) -> None:
        """Add the text of the note referred to from body paragraph n."""
        kind = ref.kind
        notes, problem = self.notes.get(kind, ({}, None))
        if problem:
            self.note_problems.append(problem)
            return
        el = notes.get(ref.number) if ref.number is not None else None
        if el is None:
            self.note_problems.append(f"refers to {kind} {ref.number or '(no number)'}, but the file has no "
                                      f"{kind} text with that number")
            return
        if el.get(_w("type"), "normal") in NOTE_SPECIAL:
            self.note_problems.append(f"refers to {kind} {ref.number}, which is a separator line, not a note")
            return
        if (kind, ref.number) in self.used_notes:
            self.note_problems.append(f"refers to {kind} {ref.number} more than once")
            return
        self.used_notes.add((kind, ref.number))
        self.note_counts[kind] += 1
        where = f"{kind} to paragraph {n}"
        self.in_note, self.note_paragraphs = kind, []
        try:
            self.blocks(el, where, "in a note")
        finally:
            self.in_note = None
        # Even an empty note needs a slot tying subsequent text to its reference.
        texts, self.note_paragraphs = self.note_paragraphs or [""], []
        for i, text in enumerate(texts):
            loc = where + (f", part {i + 1} of {len(texts)}" if len(texts) > 1 else "")
            self.paragraphs.append(Paragraph(note_text.prefix(kind, i > 0) + text, loc))

    def inline(self, parent: ET.Element, parts: list[str], hidden: list[str], para_hidden: bool) -> None:
        for child in parent:
            tag = child.tag
            if tag == _q["r"]:
                self.run(child, parts, hidden, para_hidden)
            elif tag == _q["sdt"]:
                self.content_control(child, "in a paragraph",
                                     lambda c: self.inline(c, parts, hidden, para_hidden))
            elif tag in INLINE_WRAPPERS:
                self.inline(child, parts, hidden, para_hidden)
            elif tag in INLINE_KNOWN:
                pass
            elif tag == "{%s}AlternateContent" % MC:
                self.alternate(child, "in a paragraph")
            else:
                self.unrecognised(child, "in a paragraph")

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
            tag = child.tag
            if tag == _q["t"]:
                self.consumed.add(id(child))
                out.append(child.text or "")
            elif tag in (_q["tab"], _q["ptab"], _q["br"], _q["cr"]):
                out.append(" ")
            elif tag == _q["noBreakHyphen"]:
                out.append("-")
            elif tag == _q["softHyphen"]:
                continue
            elif tag in NOTE_REFS:
                out.append(_NoteRef(NOTE_REFS[tag], _note_id(child)))
            elif tag in RUN_KNOWN:
                continue  # metadata, or reported by the feature scan
            elif tag == "{%s}AlternateContent" % MC:
                self.alternate(child, "in a run")
            else:
                self.unrecognised(child, "in a run")


def _with_note_marks(parts: list) -> str:
    """Normalize a paragraph's text, with a note marker at each note reference.

    Markers are inserted after normalization (through a placeholder that does
    not occur in the paragraph), so normalization cannot remove them and
    spaces around a reference are compared exactly as written.
    """
    if not any(isinstance(x, _NoteRef) for x in parts):
        return normalize("".join(parts))
    strings = "".join(x for x in parts if isinstance(x, str))
    holder = next(chr(c) for c in range(0xE000, 0xF900) if chr(c) not in strings)
    text = normalize("".join(holder if isinstance(x, _NoteRef) else x for x in parts))
    pieces = text.split(holder)
    refs = [x for x in parts if isinstance(x, _NoteRef)]
    assert len(pieces) == len(refs) + 1
    out = [pieces[0]]
    for ref, piece in zip(refs, pieces[1:]):
        out.append(note_text.reference(ref.kind))
        out.append(piece)
    return "".join(out)


def _excerpt(text: str, limit: int = 80) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _read_docx(data: bytes, name: str, result: ReadResult, headers_footers: bool = False) -> None:
    def error(kind: str, message: str, excerpt: str = "") -> None:
        result.findings.append(Finding(ERROR, kind, f"{name}: {message}", source=name,
                                       actual=_excerpt(excerpt) if excerpt else ""))

    def note(message: str) -> None:
        result.findings.append(Finding(NOTE, "Document note", f"{name}: {message}", source=name))

    def uncovered(message: str) -> None:
        result.findings.append(Finding(NOTE, NOT_CHECKED, f"{name}: {message}", source=name))

    def strict() -> None:
        error("Unsupported document", "uses the 'Strict Open XML' format, which version 1 does not read. "
              "Save it from Word as a normal Word Document (.docx).")

    try:
        preflight(data)
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            zf._safety_budget = XMLBudget(zf)
            part = _main_part_name(zf)
            root = _read_zip_xml(zf, part)
            styles, styles_problem = _load_styles(zf, part)
            if headers_footers:   # compared by check.py against the manifest's approved list
                result.header_footer, result.header_footer_unreadable = _header_footer_paragraphs(
                    zf, part, _StyleInfo(styles))
                hf_count, hf_text, hf_unreadable = 0, "", False
            else:
                hf_count, hf_text, hf_unreadable = _header_footer_text(zf, part)
            notes = _load_notes(zf, part)
    except zipfile.BadZipFile:
        error("Unreadable input", "is not a valid .docx file. It may be damaged, password-protected, "
              "or an older .doc file renamed to .docx.")
        return
    except ResourceLimit:
        raise
    except opc.StrictFormat:
        strict()
        return
    except (ET.ParseError, ValueError, RuntimeError, NotImplementedError, EOFError) as exc:
        error("Unreadable input", f"could not be read as a Word document ({exc}).")
        return
    if root is None:
        error("Unreadable input", "does not contain a Word document body (word/document.xml).")
        return
    if root.tag.startswith("{%s}" % STRICT_W):
        strict()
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
    # Notes referred to from the main text are displayed with it, so they are
    # scanned and checked for omitted text exactly like the main text.
    roots, seen_notes = [body], set()
    for el in body.iter():
        if el.tag in NOTE_REFS:
            table = notes[NOTE_REFS[el.tag]][0] or {}
            found = table.get(_note_id(el))
            if found is not None and id(found) not in seen_notes:
                seen_notes.add(id(found))
                roots.append(found)
    fallback = {id(el) for root_el in roots for fb in root_el.iter("{%s}Fallback" % MC) for el in fb.iter()}
    counts: dict[str, int] = {}
    fallback_counts: dict[str, int] = {}
    for el in (el for root_el in roots for el in _field_text(root_el, counts)):
        tag = el.tag if isinstance(el.tag, str) else ""
        key = None
        if tag.startswith("{%s}" % W):
            local = tag[len(W) + 2:]
            if local in TRACKED:
                key = "tracked"
            elif local == "txbxContent":
                key = "textbox"
            elif local == "sym":
                key = "sym"
            elif local == "subDoc":
                key = "subdoc"
            elif local == "contentPart":
                key = "contentpart"
            elif local == "altChunk":
                key = "altchunk"
            elif local in GENERATED_TEXT:
                key = "generated"
            elif local in ("drawing", "pict", "object"):
                key = "image"
            elif local == "commentReference":
                key = "comment"
            elif local == "fldSimple" or (local == "fldChar" and el.get(_w("fldCharType")) == "begin"):
                key = "field"   # a field has a begin, a separate and an end mark: one field
        elif tag.startswith("{%s}" % M) and tag.endswith(("}oMath", "}oMathPara")):
            key = "math"
        if key:
            target = fallback_counts if id(el) in fallback else counts
            target[key] = target.get(key, 0) + 1
    for key, n in fallback_counts.items():
        counts.setdefault(key, n)

    if counts.get("note_in_code"):
        error("Native footnotes/endnotes", "has a note reference inside a field instruction. "
              "It may disappear from the displayed text. Check the reference in Word.")
    if counts.get("tracked"):
        error("Tracked changes", f"contains {counts['tracked']} tracked-change (revision) mark(s). "
              "The visible text depends on whether changes are accepted, so this file cannot pass. "
              "In Word use Review > Accept/Reject all changes, save a copy, and check that copy. "
              "(Any differences listed below assume all changes were accepted.)")
    if counts.get("textbox"):
        error("Unsupported content", f"contains {counts['textbox']} text box(es) or shape(s) with text; "
              "their text is not part of the checked reading order.")
    if counts.get("sym"):
        error("Unsupported content", f"contains {counts['sym']} inserted symbol character(s) "
              "(Insert > Symbol) whose text cannot be extracted reliably.")
    if counts.get("subdoc"):
        error("Linked subdocument", f"contains {counts['subdoc']} linked subdocument(s) (a master document). "
              "Their text is stored in separate files that were not checked, so this file cannot pass. "
              "In Word open View > Outline, click Show Document and Expand Subdocuments, select all, "
              "click Unlink, save a copy as a normal .docx, and check that copy.")
    if counts.get("contentpart"):
        error("Unsupported content", f"contains {counts['contentpart']} content part(s) (for example ink "
              "drawn with a pen) stored in a separate part of the file; that material is not checked.")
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

    extractor = _DocxExtractor(name, _StyleInfo(styles), notes)
    extractor.blocks(body, "")
    if extractor.note_problems:
        problems = list(dict.fromkeys(extractor.note_problems))
        error("Native footnotes/endnotes", f"{'; '.join(problems[:3])}"
              f"{f' (and {len(problems) - 3} more)' if len(problems) > 3 else ''}. The note text cannot be "
              "read as Word would show it, so this file cannot pass. Save the file again from Word and "
              "check that copy.")
    footnotes, endnotes = extractor.note_counts["footnote"], extractor.note_counts["endnote"]
    if footnotes or endnotes:
        found = " and ".join(f"{n} {kind}{'s' if n != 1 else ''}" for n, kind in
                             ((footnotes, "footnote"), (endnotes, "endnote")) if n)
        note(f"contains {found}. Each note's text is compared right after the paragraph that refers to it "
             "(shown as \"[footnote text]\" or \"[endnote text]\"), and its place in the paragraph is "
             "shown as \"[footnote]\" or \"[endnote]\". Note numbers are not compared, because Word "
             "numbers notes automatically.")
    if extractor.unrecognized:
        found = ", ".join(f"{name} {position}" + (f" ({count} times)" if count > 1 else "")
                          + (", contains text" if has_text else "")
                          for (name, position), (count, has_text) in sorted(extractor.unrecognized.items()))
        uncovered(f"contains Word content that the checker does not recognise, so it was not compared: "
                  f"{found}. This usually comes from another program or a newer Word feature. Save the "
                  "file again from Word as a normal .docx; if this note remains, check that content by eye.")
    if extractor.symbol_fonts:
        uncovered(f"uses symbol font(s) ({', '.join(sorted(extractor.symbol_fonts))}) for some text. Text in "
                  "a symbol font is compared as the letters stored in the file, not as the symbols a reader sees.")

    if extractor.hidden_excerpts:
        error("Hidden text", f"contains {len(extractor.hidden_excerpts)} paragraph(s) with hidden text "
              "(hidden formatting or merged cells). Hidden text is not visible to readers, so this file cannot pass. "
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
    in_textboxes = {id(t) for root_el in roots for box in root_el.iter(_w("txbxContent"))
                    for t in box.iter(_w("t"))}
    missed = [t.text for root_el in roots for t in root_el.iter(_w("t"))
              if id(t) not in extractor.consumed and id(t) not in in_textboxes and normalize(t.text or "")]
    if missed:
        unknown = sorted({name for name, _ in extractor.unrecognized})
        error("Omitted text", f"{len(missed)} piece(s) of text are stored in parts of the document that "
              "version 1 does not read"
              f"{' (unrecognized Word elements: ' + ', '.join(unknown) + ')' if unknown else ''}. "
              "This text would not be compared.", normalize(" ".join(missed)))
    result.paragraphs = extractor.paragraphs
