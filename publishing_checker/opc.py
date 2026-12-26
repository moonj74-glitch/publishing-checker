"""Validate the supported OPC package interpretation before selecting content."""

import posixpath

from .limits import ResourceLimit
from .docx_limits import MAX_RELATIONSHIPS

REL_NS = 'http://schemas.openxmlformats.org/package/2006/relationships'
OFFICE_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
CONTENT_NS = 'http://schemas.openxmlformats.org/package/2006/content-types'
MAIN_TYPE = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml'
STRICT_REL = 'http://purl.oclc.org/ooxml/officeDocument/relationships/'
ROLES = {'officeDocument', 'styles', 'header', 'footer', 'footnotes', 'endnotes'}


class StrictFormat(ValueError):
    """The file is in Word's Strict Open XML format, which this program does not read."""


def relationships(root):
    if root is None:
        return []
    if root.tag != '{%s}Relationships' % REL_NS:
        raise ValueError('Invalid package relationship root.')
    result, ids = [], set()
    for rel in root:
        if rel.tag != '{%s}Relationship' % REL_NS or len(rel):
            raise ValueError('Nested or unknown relationship records are unsupported.')
        rid, kind = rel.get('Id'), rel.get('Type', '')
        if not rid or rid in ids or not kind:
            raise ValueError('Missing or duplicate relationship identity.')
        ids.add(rid)
        role = kind.rsplit('/', 1)[-1]
        if kind == STRICT_REL + 'officeDocument':
            raise StrictFormat('Strict Open XML package.')
        if role in ROLES and kind != OFFICE_REL + role:
            raise ValueError('Unsupported or ambiguous Word relationship type.')
        if rel.get('TargetMode', 'Internal') not in ('Internal', 'External'):
            raise ValueError('Unknown relationship target mode.')
        result.append(rel)
        if len(result) > MAX_RELATIONSHIPS:
            raise ResourceLimit('Too many package relationships.')
    return result


def target(part, rel):
    value = rel.get('Target', '')
    if not value or any(c in value for c in '\\%?#:') or value.startswith('//'):
        raise ValueError('Ambiguous or unsupported package-part target.')
    name = posixpath.normpath(value.lstrip('/') if value.startswith('/') else
                             posixpath.join(posixpath.dirname(part), value))
    if name in ('', '.', '..') or name.startswith('../'):
        raise ValueError('Package relationship escapes its package.')
    return name


def main_part(read_xml):
    rels = relationships(read_xml('_rels/.rels'))
    main = [r for r in rels if r.get('Type') == OFFICE_REL + 'officeDocument']
    if len(main) != 1 or main[0].get('TargetMode', 'Internal') != 'Internal':
        raise ValueError('Exactly one internal Word document relationship is required.')
    part = target('', main[0])
    types = read_xml('[Content_Types].xml')
    if types is None or types.tag != '{%s}Types' % CONTENT_NS:
        raise ValueError('Missing or invalid package content types.')
    overrides, defaults = {}, {}
    for record in types:
        if len(record):
            raise ValueError('Nested content-type records are unsupported.')
        if record.tag == '{%s}Override' % CONTENT_NS:
            name = record.get('PartName', '')
            if not name.startswith('/') or name in overrides:
                raise ValueError('Missing or duplicate content-type part name.')
            overrides[name] = record.get('ContentType')
        elif record.tag == '{%s}Default' % CONTENT_NS:
            extension = record.get('Extension', '').lower()
            if not extension or extension in defaults:
                raise ValueError('Missing or duplicate default content type.')
            defaults[extension] = record.get('ContentType')
        else:
            raise ValueError('Unknown content-type record.')
    kind = overrides.get('/' + part, defaults.get(part.rsplit('.', 1)[-1].lower()))
    if kind != MAIN_TYPE:
        raise ValueError('The selected part is not a supported Word document content type.')
    return part
