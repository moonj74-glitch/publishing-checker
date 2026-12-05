"""Preflight ZIP metadata and bound all XML parsing before building trees."""

import struct
import xml.etree.ElementTree as ET

from .limits import ResourceLimit

MAX_MEMBERS = 1024
MAX_DIRECTORY = 2 * 1024 * 1024
# Declared sizes of all members. Only XML parts are ever decompressed, and they
# have their own budgets below; pictures count here but are never expanded.
MAX_EXPANDED = 1024 * 1024 * 1024
# About 300 bytes of memory and 4 microseconds per parsed node: 1,000,000 nodes
# is roughly 300 MB, enough for a 250,000-word book with ordinary formatting
# (Word splits each paragraph into several formatted runs).
MAX_XML_TOTAL = 64 * 1024 * 1024
MAX_XML_NODES = 1_000_000
MAX_XML_TEXT = 8_000_000
MAX_XML_DEPTH = 64
MAX_RELATIONSHIPS = 256
MAX_RATIO = 200
MAX_PART_BYTES = 48 * 1024 * 1024   # one XML part (the main text); styles and relationships are smaller

# "Strict Open XML" (ISO/IEC 29500 Strict, version 1.8.0) uses its own namespace names for the
# same elements. Only these exact names are translated to their usual ("Transitional") names
# while parsing, so the Word reader applies exactly the same rules to both. Any other Strict
# namespace stays as it is and is reported as unrecognised content, never read as Word text.
STRICT_NAMESPACES = {
    "http://purl.oclc.org/ooxml/wordprocessingml/main":
        "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "http://purl.oclc.org/ooxml/officeDocument/relationships":
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "http://purl.oclc.org/ooxml/officeDocument/math":
        "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "http://purl.oclc.org/ooxml/drawingml/main":
        "http://schemas.openxmlformats.org/drawingml/2006/main",
    "http://purl.oclc.org/ooxml/drawingml/wordprocessingDrawing":
        "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "http://purl.oclc.org/ooxml/drawingml/picture":
        "http://schemas.openxmlformats.org/drawingml/2006/picture",
}
STRICT_RELATIONSHIPS = "http://purl.oclc.org/ooxml/officeDocument/relationships/"
TRANSITIONAL_RELATIONSHIPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
PACKAGE_RELATIONSHIP = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"


def _strict_name(name: str) -> str | None:
    """The usual name for a Strict element or attribute name, or None if it is not Strict."""
    if name.startswith("{"):
        ns, _, local = name[1:].partition("}")
        usual = STRICT_NAMESPACES.get(ns)
        if usual:
            return "{%s}%s" % (usual, local)
    return None


def preflight(data: bytes) -> None:
    # Check the directory *before* ZipFile constructs a ZipInfo for each member.
    end = data.rfind(b"PK\x05\x06", max(0, len(data) - 65557))
    if end < 0 or end + 22 > len(data):
        raise ResourceLimit("Missing or invalid ZIP end record.")
    _, disk, start_disk, disk_count, count, size, offset, comment = struct.unpack_from(
        "<4s4H2LH", data, end)
    if (disk or start_disk or disk_count != count or count == 65535
            or size == 0xFFFFFFFF or offset == 0xFFFFFFFF):
        raise ResourceLimit("Multi-disk and ZIP64 documents are not supported.")
    if (end + 22 + comment != len(data) or size > MAX_DIRECTORY
            or offset + size != end or count > MAX_MEMBERS):
        raise ResourceLimit("ZIP directory exceeds limits or has inconsistent offsets.")
    pos, seen = offset, 0
    while pos < end:
        if pos + 46 > end or data[pos:pos + 4] != b"PK\x01\x02":
            raise ResourceLimit("Invalid ZIP directory entry.")
        name, extra, note = struct.unpack_from("<3H", data, pos + 28)
        method = struct.unpack_from('<H', data, pos + 10)[0]
        if method not in (0, 8):
            raise ResourceLimit('DOCX supports only stored or deflated ZIP members.')
        pos += 46 + name + extra + note
        seen += 1
        if seen > MAX_MEMBERS or pos > end:
            raise ResourceLimit("ZIP member count or directory exceeds safety limits.")
    if seen != count:
        raise ResourceLimit("Inconsistent ZIP member count.")


class XMLBudget:
    def __init__(self, zf):
        self.bytes = self.nodes = self.text = 0
        self.cache = {}
        self.relationships = {}
        self.strict = False   # set when a Strict Open XML name was translated
        names = set()
        expanded = 0
        for info in zf.infolist():
            if info.compress_type not in (0, 8):
                raise ResourceLimit('DOCX supports only stored or deflated ZIP members.')
            if info.filename in names:
                raise ResourceLimit("Duplicate ZIP member names are not supported.")
            names.add(info.filename)
            expanded += info.file_size
            if expanded > MAX_EXPANDED:
                raise ResourceLimit("ZIP expanded-size budget exceeded.")
            if info.file_size > max(1, info.compress_size) * MAX_RATIO:
                raise ResourceLimit("ZIP compression ratio exceeds the safety limit.")
        self.names = names

    def parse(self, zf, part):
        if part in self.cache:
            return self.cache[part]
        if part not in self.names:
            return None
        info = zf.getinfo(part)
        limit = (256 * 1024 if part.endswith(".rels") else
                 2 * 1024 * 1024 if part.endswith("styles.xml") else
                 MAX_PART_BYTES)
        if info.file_size > limit or self.bytes + info.file_size > MAX_XML_TOTAL:
            raise ResourceLimit("XML part or cumulative XML byte budget exceeded.")
        parser = ET.XMLParser(target=LimitedTree(self))
        used = 0
        with zf.open(info) as fh:
            while True:
                chunk = fh.read(min(65536, limit + 1 - used))
                if not chunk:
                    break
                used += len(chunk)
                self.bytes += len(chunk)
                if used > limit or self.bytes > MAX_XML_TOTAL:
                    raise ResourceLimit("XML decompression safety budget exceeded.")
                parser.feed(chunk)
        root = parser.close()
        self.cache[part] = root
        return root


class LimitedTree(ET.TreeBuilder):
    def __init__(self, budget):
        super().__init__()
        self.budget = budget
        self.depth = 0

    def doctype(self, name, pubid, system):
        raise ResourceLimit("DTD and entity declarations are not supported in the file's XML.")

    def start(self, tag, attrs):
        self.depth += 1
        self.budget.nodes += 1
        if (self.depth > MAX_XML_DEPTH or self.budget.nodes > MAX_XML_NODES
                or len(attrs) > 100):
            raise ResourceLimit("XML depth, node or attribute budget exceeded.")
        usual = _strict_name(tag)
        if usual:
            tag, self.budget.strict = usual, True
        if any(k.startswith("{http://purl.oclc.org/") for k in attrs):
            renamed = {}
            for key, value in attrs.items():
                new = _strict_name(key) or key
                if new != key:
                    self.budget.strict = True
                if new in renamed:
                    raise ValueError("An attribute is given twice (Strict and usual names).")
                renamed[new] = value
            attrs = renamed
        if tag == PACKAGE_RELATIONSHIP and attrs.get("Type", "").startswith(STRICT_RELATIONSHIPS):
            attrs = dict(attrs, Type=TRANSITIONAL_RELATIONSHIPS + attrs["Type"][len(STRICT_RELATIONSHIPS):])
            self.budget.strict = True
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)

    def data(self, data):
        self.budget.text += len(data)
        if self.budget.text > MAX_XML_TEXT:
            raise ResourceLimit("XML text budget exceeded.")
        return super().data(data)
