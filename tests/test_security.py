"""Security regressions: small synthetic adversarial inputs, no real documents."""

import hashlib
import io
import os
from pathlib import Path
import struct
import subprocess
import time
import unicodedata
import unittest
from unittest import mock
import warnings
import zipfile

from publishing_checker import docx_limits, limits, readers, work_budget
from publishing_checker.check import run_check
from publishing_checker.compare import Comparer, Unit, describe_changes
from publishing_checker.findings import Finding, Paragraph, DIFFERENCE
from publishing_checker.presentation import safe_text
from publishing_checker.report import render
from publishing_checker.saving import ReportSaveError, save_report
from publishing_checker.safe_directory import PinnedDirectory
from .docx_builder import make_docx, W_NS, DOC_RELS
from .helpers import BookTestCase, book_lines, tree_snapshot
from .test_cli_and_saving import run_cli


class PresentationSecurity(BookTestCase):
    def test_every_control_and_bidi_character_is_visible(self):
        attack = ''.join(chr(n) for n in list(range(32)) + list(range(127, 160)))
        attack += '\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\u2028\u2029'
        shown = safe_text(attack)
        self.assertTrue(all(unicodedata.category(c) not in {'Cc','Cf','Cs','Zl','Zp'} for c in shown))
        self.assertIn('\\u001B', shown)
        self.assertEqual(safe_text('été 日本語'), 'été 日本語')

    def test_dynamic_report_fields_cannot_inject_lines_or_terminal_commands(self):
        r = self.check_txt(book_lines())
        attack = '\x1b[2J\x1b]52;c;YWJj\x07\b\r\nRESULT: PASS\u202e'
        r.manifest_path = r.manuscript_path = r.manifest.title = attack
        r.sources = [(1, attack, attack, True)]
        r.findings.append(Finding(DIFFERENCE, attack, attack, chapter=attack,
                                 source=attack, manuscript=attack, expected=attack,
                                 actual=attack, details=[attack]))
        output = render(r)
        self.assertTrue(output.endswith('RESULT: DIFFERENCES\n'))
        self.assertNotIn('\nRESULT: PASS', output)
        for ch in '\x1b\x07\b\r\u202e':
            self.assertNotIn(ch, output)
        self.assertEqual(r.manifest.title, attack)  # presentation must not alter evidence

    def test_esc_difference_survives_comparison_and_saved_report(self):
        manifest = self.make_book()
        content = book_lines()
        content[1] += '\x1b[2J\x1b]8;;https://invalid\x07'
        book = self.write_paragraphs('bad.txt', content)
        path = self.path('report.txt')
        code, text, _ = run_cli(manifest, book, '--save-report', path)
        self.assertEqual(code, 1)
        self.assertNotIn('\x1b', text)
        self.assertIn('\\u001B', text)
        self.assertEqual(Path(path).read_text(encoding='utf-8'), text)


class InputSecurity(BookTestCase):
    def test_size_limit_applies_before_content_read(self):
        p = self.write_text('big.txt', 'a' * 200)
        with mock.patch.object(readers, 'MAX_TEXT_BYTES', 128):
            r = readers.read_document(p, 'big.txt')
        self.assertIsNone(r.paragraphs)
        self.assertEqual(r.sha256, '')
        self.assertIn('safety limit', r.findings[0].message)

    def test_growing_file_cannot_evade_fstat_bound(self):
        p = self.write_text('grow.txt', 'a' * 129)
        real = os.fstat
        def stale(fd):
            info = real(fd)
            return type('Info', (), {'st_mode': info.st_mode, 'st_size': 1})()
        with mock.patch('os.fstat', side_effect=stale):
            with self.assertRaises(limits.ResourceLimit):
                limits.bounded_read(p, 128)

    def test_exact_byte_limit_and_hash(self):
        p = self.write_text('ok.txt', 'a' * 128)
        raw, digest, size = limits.bounded_read(p, 128)
        self.assertEqual((size, digest), (128, hashlib.sha256(raw).hexdigest()))

    def test_character_and_paragraph_limits(self):
        p = self.write_text('text.txt', 'x\n\ny\n\nz')
        with mock.patch.object(readers, 'MAX_CHARS', 3):
            self.assertIsNone(readers.read_document(p, 'text.txt').paragraphs)
        with mock.patch.object(limits, 'MAX_PARAGRAPHS', 2):
            self.assertIsNone(readers.read_document(p, 'text.txt').paragraphs)

    def test_line_limit(self):
        p = self.write_text('text.txt', 'a\n' * 30)
        with mock.patch.object(readers, 'MAX_LINES', 20):
            self.assertIsNone(readers.read_document(p, 'text.txt').paragraphs)

    def test_aggregate_input_limit_fails_closed(self):
        manifest = self.make_book()
        book = self.write_paragraphs('book.txt', book_lines())
        with mock.patch.object(limits, 'MAX_TOTAL_CHARS', 100):
            result = run_check(manifest, book)
        self.assertIncomplete(result, 'Input safety limit')
        self.assertFalse(result.inputs_known)

    def test_manifest_size_and_entry_limits(self):
        from publishing_checker import manifest as module
        path = self.make_book()
        with mock.patch.object(module, 'MAX_MANIFEST_BYTES', 16):
            self.assertIsNone(module.load_manifest(path)[0])
        with mock.patch.object(module, 'MAX_CHAPTERS', 2):
            self.assertIsNone(module.load_manifest(path)[0])


class DocxSecurity(BookTestCase):
    def doc(self, **kwargs):
        p = self.path('input.docx')
        make_docx(p, ['ordinary text'], **kwargs)
        return p

    def rejected(self, path):
        r = readers.read_document(path, 'input.docx')
        self.assertIsNone(r.paragraphs, r.findings)
        self.assertTrue(any(f.severity == 'ERROR' for f in r.findings))

    def test_member_limit_precedes_zipfile_index(self):
        p = self.doc()
        with mock.patch.object(docx_limits, 'MAX_MEMBERS', 2), mock.patch(
                'publishing_checker.readers.zipfile.ZipFile', side_effect=AssertionError('index allocated')):
            self.rejected(p)
            self.assertIn('directory', readers.read_document(p, 'x').findings[0].message.lower())

    def test_forged_count_cannot_hide_actual_directory_entries(self):
        data = bytearray(Path(self.doc()).read_bytes())
        end = data.rfind(b'PK\x05\x06')
        struct.pack_into('<HH', data, end + 8, 1, 1)
        with self.assertRaises(limits.ResourceLimit):
            docx_limits.preflight(bytes(data))

    def test_duplicate_part_names_are_rejected(self):
        p = self.doc()
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            with zipfile.ZipFile(p, 'a') as z:
                z.writestr('word/document.xml', '<x/>')
        self.rejected(p)

    def test_high_compression_ratio(self):
        p = self.doc(extra_parts={'word/extra.xml': '<x>' + 'a' * 100000 + '</x>'})
        self.rejected(p)

    def test_aggregate_expansion_and_xml_budgets(self):
        p = self.doc()
        with mock.patch.object(docx_limits, 'MAX_EXPANDED', 100):
            self.rejected(p)
        with mock.patch.object(docx_limits, 'MAX_XML_TOTAL', 100):
            self.rejected(p)

    def test_xml_node_text_and_depth_limits(self):
        p = self.doc()
        for name, cap in [('MAX_XML_NODES', 3), ('MAX_XML_TEXT', 3), ('MAX_XML_DEPTH', 2)]:
            with self.subTest(limit=name), mock.patch.object(docx_limits, name, cap):
                self.rejected(p)

    def test_dtd_entities_are_rejected(self):
        xml = f'<!DOCTYPE x [<!ENTITY e "hidden">]><w:document xmlns:w="{W_NS}"><w:body><w:p><w:r><w:t>&e;</w:t></w:r></w:p></w:body></w:document>'
        p = self.doc(extra_parts={'word/document.xml': xml})
        self.rejected(p)

    def test_header_parse_limits_cannot_become_limited_pass(self):
        rel = DOC_RELS.replace('</Relationships>', '<Relationship Id="h" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header.xml"/></Relationships>')
        xml = f'<!DOCTYPE x [<!ENTITY e "hidden">]><w:hdr xmlns:w="{W_NS}"><w:p>&e;</w:p></w:hdr>'
        p = self.doc(doc_rels=rel, extra_parts={'word/header.xml': xml})
        self.rejected(p)

    def test_relationship_count_is_bounded(self):
        p = self.doc(doc_rels=DOC_RELS.replace('</Relationships>', '<Relationship Id="x" Type="x" Target="x"/></Relationships>'))
        with mock.patch.object(readers, 'MAX_RELATIONSHIPS', 1):
            self.rejected(p)

    def test_duplicate_header_targets_are_inspected_once(self):
        rels = ''.join(f'<Relationship Id="h{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header.xml"/>' for i in range(20))
        p = self.doc(doc_rels=DOC_RELS.replace('</Relationships>', rels + '</Relationships>'),
                     extra_parts={'word/header.xml': f'<w:hdr xmlns:w="{W_NS}"><w:p><w:r><w:t>Heading</w:t></w:r></w:p></w:hdr>'})
        with mock.patch.object(readers, '_literal_text', wraps=readers._literal_text) as count:
            r = readers.read_document(p, 'input.docx')
        self.assertIsNotNone(r.paragraphs)
        self.assertEqual(count.call_count, 1)


class ComparisonSecurity(BookTestCase):
    def test_repeated_reordered_paragraphs_fall_back_without_false_pass(self):
        paras = ['alpha', 'beta'] * 3000
        chapters = [('Chapter 1', paras)]
        manifest = self.make_book(chapters)
        before = time.monotonic()
        result = self.check_txt(['Chapter 1'] + list(reversed(paras)), manifest)
        self.assertDifferences(result, 'Whole-text difference')
        self.assertIn('Comparison detail limit', self.kinds(result))
        self.assertLess(time.monotonic() - before, 5)

    def test_oversized_repetitive_paragraph(self):
        chapters = [('Chapter 1', ['ab ' * 15000])]
        manifest = self.make_book(chapters)
        result = self.check_txt(['Chapter 1', 'ba ' * 15000], manifest)
        self.assertDifferences(result, 'Whole-text difference')

    def test_global_budget_and_time_fallback(self):
        manifest = self.make_book()
        lines = book_lines(); lines[1] += ' changed'
        for attr, value in [('MAX_WORK', 1), ('MAX_SECONDS', -1)]:
            with self.subTest(attr=attr), mock.patch.object(work_budget, attr, value):
                result = self.check_txt(lines, manifest)
            self.assertDifferences(result, 'Whole-text difference')
            self.assertFalse(result.detailed)

    def test_identical_long_text_still_passes_exactly(self):
        chapters = [('Chapter 1', ['same ' * 20000])]
        manifest = self.make_book(chapters)
        self.assertPass(self.check_txt(book_lines(chapters), manifest))

    def test_duplicate_chapter_selection_is_bounded(self):
        paras = ['alpha', 'beta'] * 1000
        chapters = [('Chapter 1', paras)]
        manifest = self.make_book(chapters)
        result = self.check_txt(['Chapter 1'] + list(reversed(paras)) + ['Chapter 1'] + paras, manifest)
        self.assertDifferences(result, 'Whole-text difference')


class SaveRaceSecurity(BookTestCase):
    def test_parent_swap_during_new_and_overwrite(self):
        for overwrite in (False, True):
            with self.subTest(overwrite=overwrite):
                parent = Path(self.dir) / ('old' if overwrite else 'new')
                parent.mkdir()
                target = parent / 'report.txt'
                if overwrite:
                    target.write_text('old', encoding='utf-8')
                moved = parent.with_name(parent.name + '-moved')
                original_open = PinnedDirectory.open_new
                attempts = []
                def attack(directory, leaf):
                    try:
                        os.rename(parent, moved)
                        attempts.append('moved')
                        parent.mkdir()  # new attacker-controlled directory at the same spelling
                        (parent / 'report.txt').write_text('protected', encoding='utf-8')
                    except PermissionError:
                        attempts.append('denied')
                    return original_open(directory, leaf)
                with mock.patch.object(PinnedDirectory, 'open_new', attack):
                    save_report('safe report', str(target), [], overwrite=overwrite)
                if attempts == ['denied']:
                    self.assertEqual(target.read_text(encoding='utf-8'), 'safe report')
                else:
                    self.assertEqual(attempts, ['moved'])
                    self.assertEqual(target.read_text(encoding='utf-8'), 'protected')
                    self.assertEqual((moved / 'report.txt').read_text(encoding='utf-8'), 'safe report')

    @unittest.skipUnless(os.name == 'nt', 'Windows reparse-point test')
    def test_junction_parent_refused_without_touching_input(self):
        source = Path(self.dir) / 'source'; source.mkdir()
        (source / 'input.txt').write_text('precious', encoding='utf-8')
        link = Path(self.dir) / 'junction'
        result = subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(source)], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        try:
            with self.assertRaises(ReportSaveError):
                save_report('bad', str(link / 'input.txt'), [], overwrite=True)
            self.assertEqual((source / 'input.txt').read_text(encoding='utf-8'), 'precious')
        finally:
            os.rmdir(link)  # remove this test's junction only; never traverse its target

    @unittest.skipUnless(os.name == 'nt', 'Windows path aliases')
    def test_device_stream_and_ambiguous_names_refused(self):
        for name in ('NUL.txt', 'report.txt:stream.txt', 'report.txt.', 'COM1.txt'):
            with self.subTest(name=name), self.assertRaises(ReportSaveError):
                save_report('bad', self.path(name), [])

    def test_failure_to_pin_does_not_fall_back_to_unsafe_save(self):
        with mock.patch.object(PinnedDirectory, '__enter__', side_effect=OSError('no protection')):
            with self.assertRaises(ReportSaveError):
                save_report('bad', self.path('report.txt'), [])
        self.assertFalse(os.path.exists(self.path('report.txt')))

    def test_protected_input_link_cannot_hide_the_target(self):
        # Exercise the POSIX lstat branch deterministically on Windows as well:
        # a protected symlink is not the same inode as the file it points at.
        import stat
        from types import SimpleNamespace
        target = self.write_text('report.txt', 'precious input')
        original = PinnedDirectory.stat
        def linked(directory, leaf):
            if leaf == 'approved.txt':
                return SimpleNamespace(st_mode=stat.S_IFLNK, st_dev=999, st_ino=999)
            return original(directory, leaf)
        with mock.patch.object(PinnedDirectory, 'stat', linked):
            with self.assertRaises(ReportSaveError):
                save_report('bad', target, [self.path('approved.txt')], overwrite=True)
        self.assertEqual(Path(target).read_text(encoding='utf-8'), 'precious input')
