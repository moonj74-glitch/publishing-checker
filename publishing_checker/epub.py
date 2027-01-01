"""Read an EPUB (2 or 3) into the paragraphs a reader sees, in reading order.

Version 1.7.0. The same rules as the Word reader apply: the file is only read,
every limit is enforced before work is done, anything that cannot be read
completely is an ERROR, and content that is present but not compared is named
(NOT_CHECKED), which turns a PASS into PASS (LIMITED COVERAGE).

What is read: the package's default rendition (the first rootfile in
META-INF/container.xml), its spine in order, and the text of each XHTML
document. Block elements (p, h1-h6, li, blockquote, div, table cells, ...)
end a paragraph; br counts as a space, like a line break in Word.

The XHTML is tokenized with the standard library's HTML parser: it never loads
a DTD or expands custom entities, and the shared XML budgets (bytes, nodes,
text, depth) are charged as it goes.
"""

from __future__ import annotations

import html
import posixpath
import re
import zipfile
from html.parser import HTMLParser
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from .docx_limits import MAX_PART_BYTES, MAX_XML_DEPTH, MAX_XML_NODES, MAX_XML_TEXT, MAX_XML_TOTAL
from .findings import ERROR, NOTE, Finding, Paragraph
from .limits import ResourceLimit
from .normalize import normalize

MIMETYPE = b"application/epub+zip"
CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
OPF_NS = "http://www.idpf.org/2007/opf"
ENC_NS = "http://www.w3.org/2001/04/xmlenc#"
XHTML_TYPES = {"application/xhtml+xml"}
# Font obfuscation (not DRM): the fonts are scrambled, the text is not.
FONT_OBFUSCATION = {"http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"}
MAX_SPINE = 2000

# Elements whose start or end ends the current paragraph.
BLOCK = {
    "p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "dt", "dd", "blockquote", "div", "section",
    "article", "aside", "header", "footer", "nav", "main", "figure", "figcaption", "caption",
    "table", "thead", "tbody", "tfoot", "tr", "td", "th", "pre", "address", "hr", "ul", "ol", "dl",
    "body", "html", "details", "summary", "hgroup", "center", "fieldset", "legend", "form",
}
# Inline elements whose text is read as part of the paragraph.
INLINE = {
    "a", "abbr", "b", "bdi", "bdo", "big", "cite", "code", "data", "del", "dfn", "em", "font", "i",
    "ins", "kbd", "mark", "s", "samp", "small", "span", "strike", "strong", "sub", "sup", "time",
    "tt", "u", "var", "wbr", "label", "output", "nobr",
}
SKIP = {"head", "script", "style", "template", "title", "meta", "link", "base"}
VOID = {"br", "img", "hr", "wbr", "meta", "link", "base", "input", "source", "track", "area", "col",
        "embed", "param", "image"}
MEDIA = {"img", "image", "svg", "video", "audio", "object", "embed", "iframe", "canvas", "picture"}
HIDING = re.compile(r"(?<![\w-])(?:display\s*:\s*none\b|visibility\s*:\s*(hidden|collapse)\b"
                    r"|font-size\s*:\s*0+(?:\.0+)?(?![.\d]))",
                    re.IGNORECASE)
# Style sheets that can hide text or add text: the checker does not apply CSS.
# (Letter case and other formatting are not compared in any format.)
TRANSPARENT = re.compile(r"(?<![\w-])opacity\s*:\s*[+-]?(?:0+(?:\.0+)?|\.0+)%?\s*(?:!\s*important\s*)?(?=;|}|$)", re.I)
CSS_RISK = re.compile(HIDING.pattern + "|" + TRANSPARENT.pattern + r'|(?<![\w-])content\s*:\s*(?:"|[\w-]+\()', re.IGNORECASE)
_CSS_TOKENS = re.compile(r'''/\*.*?(?:\*/|\Z)|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*' ''',
                         re.DOTALL | re.VERBOSE)


def _css(text: str) -> str:
    """Ignore comments and quoted words, retaining a token for generated strings."""
    return _CSS_TOKENS.sub(lambda m: " " if m[0].startswith("/") else '""', text)


NOTE_TYPES = re.compile(r"(^|\s)(noteref|doc-noteref)(\s|$)")


class EpubProblem(ValueError):
    """The file cannot be read as an EPUB (becomes an ERROR finding)."""


def _xml(budget, zf, name: str) -> ET.Element | None:
    return budget.parse(zf, name)


def _resolve(base_dir: str, href: str) -> str:
    """A package-relative member name for an href, refusing anything ambiguous."""
    href = href.split("#", 1)[0]
    if not href or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", href) or href.startswith(("/", "\\")):
        raise EpubProblem(f"a publication file is referred to outside the EPUB ({href!r})")
    name = posixpath.normpath(posixpath.join(base_dir, unquote(href)))
    if name in ("", ".") or name.startswith("../") or name == "..":
        raise EpubProblem(f"a publication file path leaves the EPUB ({href!r})")
    return name


def _read_member(budget, zf: zipfile.ZipFile, name: str) -> bytes:
    """Read one content document, charging the shared XML byte budget."""
    info = zf.getinfo(name)
    if info.file_size > MAX_PART_BYTES or budget.bytes + info.file_size > MAX_XML_TOTAL:
        raise ResourceLimit("XML part or cumulative XML byte budget exceeded.")
    chunks, used = [], 0
    with zf.open(info) as fh:
        while True:
            chunk = fh.read(min(65536, MAX_PART_BYTES + 1 - used))
            if not chunk:
                break
            used += len(chunk)
            budget.bytes += len(chunk)
            if used > MAX_PART_BYTES or budget.bytes > MAX_XML_TOTAL:
                raise ResourceLimit("XML decompression safety budget exceeded.")
            chunks.append(chunk)
    return b"".join(chunks)


def _decode(data: bytes, name: str) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            raise EpubProblem(f"{name} is not valid UTF-16 text")
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise EpubProblem(f"{name} is not valid UTF-8 text (byte {exc.start})")


def _plain_cdata(text: str) -> str:
    """CDATA sections as ordinary text: readers show it, but HTMLParser drops it. Inside a comment it is only words."""
    opener = re.compile(r"<!--|<!\[CDATA\[")
    out, at, unclosed = [], 0, set()
    while m := opener.search(text, at):
        close = "-->" if m[0] == "<!--" else "]]>"
        end = -1 if close in unclosed else text.find(close, m.end())
        if end < 0:
            unclosed.add(close)  # looked for once only, or a damaged page of openers takes hours
            stop = m.end()
        else:
            stop = end + 3
        if end >= 0 and close == "]]>":
            out += [text[at:m.start()], html.escape(text[m.end():end], quote=False)]
        else:
            out.append(text[at:stop])
        at = stop
    return "".join(out) + text[at:]


class _Document(HTMLParser):
    """Collect the paragraphs of one XHTML content document."""

    def __init__(self, budget, label: str, out: list, counts: dict, unknown: dict):
        super().__init__(convert_charrefs=True)
        self.budget, self.label, self.out = budget, label, out
        self.counts, self.unknown = counts, unknown
        self.stack: list[tuple[str, bool, bool, bool]] = []   # (tag, skip, hidden, media)
        self.buffer: list[str] = []
        self.hidden_text: list[str] = []

    # -- state helpers
    def _skipping(self) -> bool:
        return any(s for _, s, _, _ in self.stack)

    def _hidden(self) -> bool:
        return any(h for _, _, h, _ in self.stack)

    def _in_media(self) -> bool:
        return any(m for _, _, _, m in self.stack)

    def flush(self) -> None:
        text = normalize("".join(self.buffer))
        self.buffer.clear()
        if text:
            self.out.append(Paragraph(text, f"paragraph {len(self.out) + 1} ({self.label})"))

    # -- tokens
    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        self.budget.nodes += 1
        if self.budget.nodes > MAX_XML_NODES or len(attrs) > 100:
            raise ResourceLimit("XML depth, node or attribute budget exceeded.")
        a = {k.lower(): (v or "") for k, v in attrs}
        inside = self._in_media() or self._skipping()   # drawings, equations, head: no paragraphs
        if tag in BLOCK and not inside:
            self.flush()
        elif tag == "br" and not inside:
            self.buffer.append(" ")
        skip = tag in SKIP
        style = _css(a.get("style", ""))
        hidden = "hidden" in a or bool(HIDING.search(style))
        if TRANSPARENT.search(style):
            if len(re.findall(r"(?<![\w-])opacity\s*:", style, re.I)) == 1:
                hidden = True
            else:  # Competing declarations: do not guess which wins.
                self.counts["css_risk"] = 1
        media = tag in MEDIA
        kind = " ".join((a.get("epub:type", ""), a.get("role", "")))
        if media and not inside:
            self.counts["media"] = self.counts.get("media", 0) + 1
        if tag in ("math", "m:math"):
            self.counts["math"] = self.counts.get("math", 0) + 1
        if tag == "q":
            self.counts["q"] = self.counts.get("q", 0) + 1
        if tag in ("ruby", "rt", "rp"):
            self.counts["ruby"] = self.counts.get("ruby", 0) + (tag == "ruby")
        if tag == "li":
            self.counts["list"] = self.counts.get("list", 0) + 1
        if tag == "table":
            self.counts["table"] = self.counts.get("table", 0) + 1
        if NOTE_TYPES.search(kind):
            self.counts["noteref"] = self.counts.get("noteref", 0) + 1
        if re.search(r"(^|\s)(toc|doc-toc)(\s|$)", kind) and not inside:
            self.counts.setdefault("toc", [])
            if self.label not in self.counts["toc"]:
                self.counts["toc"].append(self.label)
        if inside:
            pass   # the parts of a drawing or equation are reported with it
        elif tag in ("epub:switch", "epub:case", "epub:default", "noscript"):
            self.unknown[tag] = self.unknown.get(tag, 0) + 1
        elif not (tag in BLOCK or tag in INLINE or skip or media or tag in VOID
                  or tag in ("math", "m:math", "q", "ruby", "rt", "rp", "rb", "rtc", "br", "svg")
                  or tag.startswith(("m:", "svg:"))):
            self.unknown[tag] = self.unknown.get(tag, 0) + 1
        if tag not in VOID:
            self.stack.append((tag, skip, hidden, media or tag in ("math", "m:math")))
            if len(self.stack) > MAX_XML_DEPTH:
                raise ResourceLimit("XML depth, node or attribute budget exceeded.")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        tag = tag.lower()
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if not any(t == tag for t, _, _, _ in self.stack):
            return   # stray end tag: nothing was opened, nothing to close
        while self.stack:
            t, _, _, _ = self.stack.pop()
            if t == tag:
                break
        if tag in BLOCK and not (self._in_media() or self._skipping()):
            self.flush()

    def handle_data(self, data):
        self.budget.text += len(data)
        if self.budget.text > MAX_XML_TEXT:
            raise ResourceLimit("XML text budget exceeded.")
        if self.stack and self.stack[-1][0] == "style" and CSS_RISK.search(_css(data)):
            self.counts["css_risk"] = 1
        if self._skipping():
            return
        if self._in_media():
            if normalize(data):
                self.counts["media_text"] = self.counts.get("media_text", 0) + 1
            return
        if self._hidden():
            if normalize(data):
                self.hidden_text.append(data)
            return
        self.buffer.append(data)

    def close(self):
        super().close()
        if self._skipping():
            raise EpubProblem(f"{self.label} ends inside an unclosed element that can hide page text")
        self.flush()


def read_epub(data: bytes, name: str, result, leave_out=()) -> None:
    """Fill result.paragraphs (or add ERROR findings) for an EPUB's bytes.
    leave_out: the manifest's "epub_leave_out" page names; those spine documents are read and
    checked like any other (hidden text, DRM, budgets) but their text is not compared."""
    from .docx_limits import XMLBudget, preflight

    def error(kind: str, message: str, excerpt: str = "") -> None:
        result.findings.append(Finding(ERROR, kind, f"{name}: {message}", source=name, actual=excerpt))

    def note(kind: str, message: str) -> None:
        result.findings.append(Finding(NOTE, kind, f"{name}: {message}", source=name))

    from .readers import NOT_CHECKED

    def uncovered(message: str) -> None:
        note(NOT_CHECKED, message)

    try:
        preflight(data)
        import io
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            budget = XMLBudget(zf)
            paragraphs, counts, unknown, hidden, nonlinear, left, wrong = _read_package(
                zf, budget, name, leave_out)
    except zipfile.BadZipFile:
        error("Unreadable input", "is not a valid EPUB file (not a ZIP package). It may be damaged.")
        return
    except ResourceLimit:
        raise
    except EpubProblem as exc:
        error("Unreadable input", f"could not be read as an EPUB: {exc}.")
        return
    except (ET.ParseError, ValueError, RuntimeError, NotImplementedError, EOFError, KeyError) as exc:
        error("Unreadable input", f"could not be read as an EPUB ({type(exc).__name__}: {exc}).")
        return

    for message in wrong:
        result.findings.append(Finding(ERROR, "Manifest problem", f'"epub_leave_out": {message}',
                                       source=name))
    if left:
        pages = ", ".join(f"{page} ({sum(len(p.text.split()) for p in paras)} words)" for page, paras in left)
        uncovered(f"has {len(left)} page(s) left out as the manifest's \"epub_leave_out\" says: {pages}. "
                  "They were read and checked for hidden or unreadable content, but their text was not "
                  "compared.")
    result.left_out = left
    if hidden:
        error("Hidden text", f"contains {len(hidden)} piece(s) of hidden text (the hidden attribute, or "
              "a style such as display:none). Hidden text is not visible to readers, so this file "
              "cannot pass.", normalize(" ".join(hidden))[:80])
    if counts.get("math"):
        error("Unsupported content", f"contains {counts['math']} equation(s) (MathML); equation text is "
              "not extracted.")
    if counts.get("media") or counts.get("media_text"):
        uncovered(f"contains {counts.get('media', 0)} picture(s), drawing(s) or media item(s); they are not "
                  "checked, including any text inside them (for example in SVG drawings).")
    if counts.get("renditions"):
        uncovered(f"has {counts['renditions'] + 1} renditions; only the first (the default) was read.")
    if counts.get("css_risk"):
        uncovered("has style sheets that can hide text, add text (CSS \"content\") or change letter case. "
                  "The checker compares the text stored in the file and does not apply style sheets.")
    if counts.get("list"):
        uncovered(f"has {counts['list']} list item(s). Their bullets or numbers are added by the reading "
                  "system and are not compared; the item text is.")
    if counts.get("q"):
        uncovered(f"has {counts['q']} quotation element(s) (q), whose quotation marks are added by the "
                  "reading system and are not compared.")
    if counts.get("ruby"):
        uncovered(f"has {counts['ruby']} ruby annotation(s) (pronunciation guides); their text is read "
                  "inline and its placement is not checked.")
    if unknown:
        found = ", ".join(f"{tag} ({n} times)" if n > 1 else tag for tag, n in sorted(unknown.items()))
        uncovered(f"contains elements the checker does not recognise: {found}. Their text is read as part "
                  "of the surrounding paragraph, but how a reading system shows them was not checked.")
    if nonlinear:
        uncovered(f"has {nonlinear} document(s) outside the main reading order (linear=\"no\", usually "
                  "pop-up notes or extras); their text was not compared.")
    if counts.get("noteref"):
        note("Document note", f"has {counts['noteref']} note reference(s). EPUB notes are compared as the "
             "text a reader sees in place (for example the note number, and the note text where the book "
             "puts it). Word footnotes in the approved files are compared differently (as [footnote]), "
             "so a book with notes is reported as different.")
    if counts.get("toc"):
        note("Document note", f"has a contents page in its reading order ({', '.join(counts['toc'])}), "
             "which repeats the chapter headings. Unless the approved text includes it (for example as "
             "the front matter file), each heading is reported as repeated and the page as added text.")
    if counts.get("table"):
        note("Document note", f"contains {counts['table']} table(s). Table text is included in reading "
             "order: row by row, cell by cell, each cell as a paragraph.")
    result.paragraphs = paragraphs


def _match_leave_out(leave_out, members, base):
    """Map each listed page to exactly one spine document; return (chosen members, problems)."""
    chosen, problems, by_member = set(), [], {}
    for page in leave_out:
        hits = [m for m in members
                if page in (m, posixpath.relpath(m, base) if base else m, posixpath.basename(m))]
        if not hits:
            problems.append(f'"{page}" is not a page in this e-book\'s reading order. Check the spelling '
                            "(letter case counts) or remove it from the list.")
        elif len(hits) > 1:
            problems.append(f'"{page}" matches more than one page ({", ".join(hits)}). Write the full '
                            "path of the one to leave out.")
        elif hits[0] in by_member:
            problems.append(f'"{page}" and "{by_member[hits[0]]}" name the same page. Keep only one.')
        else:
            by_member[hits[0]] = page
            chosen.add(hits[0])
    return chosen, problems


def _read_package(zf: zipfile.ZipFile, budget, name: str, leave_out=()):
    names = budget.names
    if "mimetype" not in names:
        raise EpubProblem("it has no mimetype file, so it is not an EPUB")
    info = zf.getinfo("mimetype")
    if info.file_size > 64:
        raise EpubProblem("its mimetype file is not the EPUB mimetype")
    if zf.read(info).strip() != MIMETYPE:
        raise EpubProblem("its mimetype file does not say application/epub+zip")
    if "META-INF/encryption.xml" in names:
        enc = _xml(budget, zf, "META-INF/encryption.xml")
        for data in (enc.iter("{%s}EncryptedData" % ENC_NS) if enc is not None else ()):
            method = data.find("{%s}EncryptionMethod" % ENC_NS)
            algorithm = method.get("Algorithm", "") if method is not None else ""
            if algorithm not in FONT_OBFUSCATION:
                raise EpubProblem("it is encrypted (DRM). Check the EPUB file produced before DRM was "
                                  "applied")
    container = _xml(budget, zf, "META-INF/container.xml")
    if container is None or container.tag != "{%s}container" % CONTAINER_NS:
        raise EpubProblem("META-INF/container.xml is missing or invalid")
    rootfiles = [r for r in container.iter("{%s}rootfile" % CONTAINER_NS)
                 if r.get("media-type") == "application/oebps-package+xml"]
    if not rootfiles:
        raise EpubProblem("it names no package document")
    opf_name = _resolve("", rootfiles[0].get("full-path", ""))
    counts: dict = {"renditions": len(rootfiles) - 1} if len(rootfiles) > 1 else {}
    opf = _xml(budget, zf, opf_name)
    if opf is None or opf.tag != "{%s}package" % OPF_NS:
        raise EpubProblem(f"its package document {opf_name} is missing or invalid")
    base = posixpath.dirname(opf_name)
    manifest_el = opf.find("{%s}manifest" % OPF_NS)
    spine_el = opf.find("{%s}spine" % OPF_NS)
    if manifest_el is None or spine_el is None:
        raise EpubProblem("its package document has no manifest or no spine")
    items = {}
    css_names = []
    for item in manifest_el.findall("{%s}item" % OPF_NS):
        iid, href, media = item.get("id"), item.get("href", ""), item.get("media-type", "")
        if not iid or iid in items:
            raise EpubProblem("its package document has a missing or duplicate item id")
        items[iid] = (href, media)
        if media == "text/css":
            css_names.append(_resolve(base, href))
    refs = spine_el.findall("{%s}itemref" % OPF_NS)
    if not refs:
        raise EpubProblem("its reading order (spine) is empty")
    if len(refs) > MAX_SPINE:
        raise ResourceLimit("Too many documents in the EPUB reading order.")

    unknown: dict = {}
    hidden: list = []
    paragraphs: list[Paragraph] = []
    nonlinear = 0
    for css in css_names:
        if css in names:
            text = _read_member(budget, zf, css).decode("utf-8", "replace")   # only scanned
            if CSS_RISK.search(_css(text)):
                counts["css_risk"] = 1
    seen = set()
    spine = []
    for ref in refs:
        idref = ref.get("idref")
        if idref not in items:
            raise EpubProblem(f"its reading order refers to a missing item ({idref!r})")
        href, media = items[idref]
        member = _resolve(base, href)
        if member in seen:
            raise EpubProblem(f"its reading order lists {posixpath.basename(member)} more than once")
        seen.add(member)
        if media not in XHTML_TYPES:
            raise EpubProblem(f"its reading order contains {posixpath.basename(member)} of type "
                              f"{media or '(none)'}, which is not supported")
        if member not in names:
            raise EpubProblem(f"its reading order refers to {member}, which is missing from the file")
        spine.append((member, ref.get("linear", "yes") != "no"))
    chosen, wrong = _match_leave_out(leave_out, [m for m, _ in spine], base)
    left = []
    for member, linear in spine:
        text = _decode(_read_member(budget, zf, member), member)
        target = paragraphs if linear and member not in chosen else []
        doc = _Document(budget, posixpath.basename(member), target, counts, unknown)
        doc.feed(_plain_cdata(text))
        doc.close()
        hidden.extend(doc.hidden_text)
        if member in chosen:
            left.append((posixpath.basename(member), target))
        elif not linear and target:
            nonlinear += 1
    if counts.get("toc"):   # a left-out contents page does not repeat headings in the compared text
        counts["toc"] = [t for t in counts["toc"] if t not in {page for page, _ in left}]
    return paragraphs, counts, unknown, hidden, nonlinear, left, wrong
