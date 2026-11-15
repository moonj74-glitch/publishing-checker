"""Reproductions for the third independent repository scan, no real user files."""

import os
import stat
from pathlib import Path
from types import SimpleNamespace
from unittest import mock, skipUnless
from xml.sax.saxutils import escape

from publishing_checker import gui, saving
from publishing_checker.check import run_check, PASS_LIMITED
from publishing_checker.presentation import safe_text, report_filename
from publishing_checker.safe_directory import PinnedDirectory
from publishing_checker.saving import save_report, ReportSaveError
from . import test_gui_logic
from .docx_builder import make_docx
from .test_docx_coverage import field, footer, FOOTER_RELS
from .helpers import BookTestCase, book_lines


class GuiDeliverySecurity(BookTestCase):
    open_window = test_gui_logic.GuiLogic.open_window

    def completed(self):
        m, b, cmd = self.open_window()
        m.set(self.make_book()); b.set(self.write_paragraphs('book.txt', book_lines()))
        window = cmd['Run check'].__self__
        result = run_check(m.get(), b.get())
        window.finished.put((window.current_inputs(), result, gui.render(result), None))
        return window

    def assert_stale(self, window):
        self.assertIsNone(window.result)
        self.assertEqual(window.status_var.get(), gui.STALE)
        self.assertEqual(window.save_button.configure.call_args.kwargs['state'], 'disabled')
        self.assertNotIn('RESULT: PASS', self.box.insert.call_args.args[1])

    def test_edit_after_worker_completion_before_collect(self):
        window = self.completed()
        Path(self.path('book.txt')).write_text('changed')
        window.collect()
        self.assert_stale(window)

    def test_same_size_restored_timestamp_change_during_baseline(self):
        window = self.completed()
        real = gui._stat
        changed = []
        def snapshot(path):
            if path.endswith('book.txt') and not changed:
                changed.append(True)
                st = os.stat(path)
                data = Path(path).read_bytes()
                Path(path).write_bytes(b'X' + data[1:])
                os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            return real(path)
        with mock.patch.object(gui, '_stat', side_effect=snapshot):
            window.collect()
        self.assert_stale(window)

    def test_unchanged_delivery_keeps_valid_pass(self):
        window = self.completed(); window.collect()
        self.assertIsNotNone(window.result)
        self.assertIn('RESULT: PASS', self.box.insert.call_args.args[1])

    def test_raw_paths_separate_from_readonly_escaped_displays(self):
        m, b, cmd = self.open_window()
        attack = '  résumé\u202e\u2066\x00\x85\u2028\u2029\ud800.txt  '
        m.set(attack); b.set(attack)
        window = cmd['Run check'].__self__
        self.assertEqual(window.current_inputs(), (attack, attack))
        self.assertEqual(window.manifest_display.get(), safe_text(attack))
        self.assertEqual(window.manuscript_display.get(), safe_text(attack))
        # Path fields may be classic or themed (ttk) entries; the window's only
        # other entry is the find box. No entry may edit or show a raw path.
        entries = self.tk.Entry.call_args_list + self.tk.ttk.Entry.call_args_list
        displays = (window.manifest_display, window.manuscript_display)
        path_entries = [c for c in entries if c.kwargs.get('textvariable') in displays]
        self.assertEqual(len(path_entries), 2)
        for call in path_entries:
            self.assertEqual(call.kwargs['state'], 'readonly')
        for call in entries:
            self.assertNotIn(call.kwargs.get('textvariable'), (window.manifest_var, window.manuscript_var))
            self.assertIn(call.kwargs.get('textvariable'), displays + (window.find_var,))

    def test_suggested_filename_never_contains_escapes_or_controls(self):
        for control in ('\u202e', '\u2066', '\x01', '\x85', '\u2028', '\u2029', '\ud800', '\\', '/'):
            name = report_filename('book' + control)
            self.assertEqual(name, safe_text(name))
            self.assertNotIn('\\', name); self.assertNotIn('/', name)
        self.assertEqual(report_filename('été – 本'), 'été – 本 - check report.txt')


class HeaderFieldSecurity(BookTestCase):
    def result(self, content):
        manifest = self.make_book()
        path = self.path('assembled.docx')
        make_docx(path, book_lines(), doc_rels=FOOTER_RELS,
                  extra_parts={'word/footer1.xml': footer(content)})
        return run_check(manifest, path)

    def test_simple_and_complex_data_fields_cannot_get_plain_pass(self):
        for code in ('QUOTE "omitted words"', 'DOCVARIABLE secret', 'INCLUDETEXT "file:///private.txt"',
                     'DDEAUTO command', 'DATE', 'PAGE \\# "omitted words"'):
            for simple in (False, True):
                with self.subTest(code=code, simple=simple):
                    xml = ('<w:fldSimple w:instr="' + escape(code, {'"': '&quot;'})
                           + '"><w:r><w:t>omitted words</w:t></w:r></w:fldSimple>') if simple else field(code, 'omitted words')
                    self.assertEqual(self.result(xml).status, PASS_LIMITED)

    def test_nested_and_malformed_fields_are_unchecked(self):
        for xml in (
            field('PAGE', '1').replace('<w:r><w:t>1</w:t></w:r>', field('QUOTE "hidden"', 'hidden')),
            '<w:fldSimple w:instr="PAGE">' + field('PAGE', '1') + '</w:fldSimple>',
            '<w:fldSimple w:instr="PAGE"><w:fldSimple w:instr="PAGE"/></w:fldSimple>',
            '<w:r><w:fldChar w:fldCharType="end"/></w:r>',
            '<w:r><w:instrText>QUOTE hidden</w:instrText></w:r>',
            field('PAGE', '1').replace('<w:r><w:fldChar w:fldCharType="end"/></w:r>', ''),
            field('PAGE', '1').replace('w:fldCharType="separate"', 'w:fldCharType="begin"'),
        ):
            with self.subTest(xml=xml):
                self.assertEqual(self.result(xml).status, PASS_LIMITED)

    def test_only_narrow_recognized_furniture_remains_exempt(self):
        for code in ('PAGE', 'NUMPAGES', 'SECTIONPAGES', 'STYLEREF "Heading 1"', 'PAGE \\* MERGEFORMAT'):
            with self.subTest(code=code):
                self.assertPass(self.result(field(code, '1')))


class SaveHandleSecurity(BookTestCase):
    @skipUnless(os.name == 'nt', 'Windows handle sharing')
    def test_written_handle_blocks_source_rename_delete_and_write_until_published(self):
        real = saving._write
        for overwrite in (False, True):
            name = 'old.txt' if overwrite else 'new.txt'
            target = self.path(name)
            if overwrite: Path(target).write_text('old')
            attempts = []
            def race(fd, data):
                real(fd, data)
                self.assertGreater(os.fstat(fd).st_size, 0)
                leaf = next(Path(self.dir).glob('*.tmp'))
                for operation in (lambda: leaf.rename(leaf.with_suffix('.swapped')),
                                  lambda: leaf.unlink(), lambda: leaf.write_text('attacker bytes')):
                    with self.assertRaises(PermissionError): operation()
                    attempts.append(1)
            with mock.patch.object(saving, '_write', side_effect=race):
                save_report('correct report', target, [], overwrite=overwrite)
            self.assertEqual(len(attempts), 3)
            self.assertEqual(Path(target).read_text(), 'correct report')
        self.assertEqual(sorted(os.listdir(self.dir)), ['new.txt', 'old.txt'])

    def test_changed_leaf_identity_is_refused_and_cleanup_uses_original(self):
        real = PinnedDirectory.stat
        from publishing_checker import safe_directory
        for overwrite in (False, True):
            target = self.path('report.txt')
            if overwrite: Path(target).write_text('original')
            after_write = []
            write = saving._write
            def written(fd, data):
                write(fd, data); after_write.append(True)
            def replaced(directory, leaf):
                info = real(directory, leaf)
                if after_write and (leaf.endswith('.tmp') or not overwrite):
                    return SimpleNamespace(st_mode=stat.S_IFREG, st_dev=999, st_ino=999)
                return info
            with mock.patch.object(saving, '_write', written), mock.patch.object(PinnedDirectory, 'stat', replaced):
                with self.assertRaises(ReportSaveError):
                    save_report('new', target, [], overwrite=overwrite)
            if overwrite: self.assertEqual(Path(target).read_text(), 'original')
            else: self.assertFalse(Path(target).exists())

    def test_private_directory_gate_precedes_any_write(self):
        with mock.patch.object(PinnedDirectory, 'require_private', side_effect=OSError('other writers')):
            with self.assertRaisesRegex(ReportSaveError, 'other writers'):
                save_report('secret', self.path('new.txt'), [])
        self.assertEqual(os.listdir(self.dir), [])

    @skipUnless(os.name == 'nt', 'Windows DACL')
    def test_actual_shared_directory_is_refused(self):
        import ctypes as c
        from ctypes import wintypes as w
        folder = self.path('shared'); os.mkdir(folder)
        adv, kernel = c.WinDLL('advapi32', use_last_error=True), c.WinDLL('kernel32')
        convert = adv.ConvertStringSecurityDescriptorToSecurityDescriptorW
        convert.argtypes, convert.restype = [w.LPCWSTR, w.DWORD, w.LPVOID, w.LPVOID], w.BOOL
        apply = adv.SetFileSecurityW
        apply.argtypes, apply.restype = [w.LPCWSTR, w.DWORD, w.LPVOID], w.BOOL
        kernel.LocalFree.argtypes = [w.LPVOID]
        descriptor = w.LPVOID()
        self.assertTrue(convert('D:P(A;OICI;FA;;;WD)', 1, c.byref(descriptor), None))
        try: self.assertTrue(apply(folder, 4 | 0x80000000, descriptor))
        finally: kernel.LocalFree(descriptor)
        with self.assertRaisesRegex(ReportSaveError, 'other writers'):
            save_report('secret', os.path.join(folder, 'report.txt'), [])
        self.assertEqual(os.listdir(folder), [])

    def test_posix_metadata_open_is_nonblocking_and_rejects_fifo(self):
        directory = PinnedDirectory(self.dir); directory.fd = 123
        # Exercise the algorithm on Windows; actual POSIX execution is separate.
        with mock.patch.object(os, 'O_NOFOLLOW', 131072, create=True), mock.patch.object(os, 'O_NONBLOCK', 2048, create=True), \
                mock.patch.object(PinnedDirectory, '_linux_acl_model'), \
                mock.patch.object(os, 'open', return_value=456) as opened, \
                mock.patch.object(os, 'fstat', return_value=SimpleNamespace(st_mode=stat.S_IFIFO)), \
                mock.patch.object(os, 'close') as closed:
            with self.assertRaisesRegex(OSError, 'regular'):
                directory._posix_metadata('report.txt')
        self.assertTrue(opened.call_args.args[1] & 2048)
        closed.assert_called_once_with(456)

    @skipUnless(os.name == 'posix', 'POSIX permissions and live FIFO')
    def test_posix_live_fifo_and_shared_directory_refused(self):
        with PinnedDirectory(self.dir) as directory:
            os.mkfifo(self.path('report.txt'))
            with self.assertRaisesRegex(OSError, 'regular'):
                directory._posix_metadata('report.txt')
            os.chmod(self.dir, 0o777)
            try:
                with self.assertRaisesRegex(ReportSaveError, 'private'):
                    save_report('secret', self.path('new.txt'), [])
            finally: os.chmod(self.dir, 0o700)
