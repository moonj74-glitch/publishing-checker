"""Decoder, publication-freshness and filesystem-ACL boundary regressions."""

import io
import os
import sys
import struct
import zipfile
from pathlib import Path
from unittest import mock, skipUnless

from publishing_checker import docx_limits, saving, gui, safe_directory
from publishing_checker.check import run_check
from publishing_checker.limits import ResourceLimit
from publishing_checker.safe_directory import PinnedDirectory
from publishing_checker.saving import save_report, ReportSaveError
from .helpers import BookTestCase, book_lines
from .docx_builder import make_docx
from .test_cli_and_saving import run_cli
from . import test_gui_logic


class CompressionSecurity(BookTestCase):
    def test_lzma_and_bzip_members_rejected_before_decoder_initialization(self):
        manifest = self.make_book()
        file = self.path('book.docx'); make_docx(file, book_lines())
        original = Path(file).read_bytes()
        for method in (zipfile.ZIP_LZMA, zipfile.ZIP_BZIP2):
            stream = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(original)) as src, zipfile.ZipFile(stream, 'w', compression=method) as dst:
                for info in src.infolist(): dst.writestr(info.filename, src.read(info.filename))
            Path(file).write_bytes(stream.getvalue())
            with mock.patch.object(zipfile, '_get_decompressor', side_effect=AssertionError('decoder reached')) as decoder:
                self.assertIncomplete(run_check(manifest, file))
                decoder.assert_not_called()

    def test_unknown_compression_method_rejected_in_raw_preflight(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as z: z.writestr('word/document.xml', '<document/>')
        raw = bytearray(stream.getvalue()); pos = raw.index(b'PK\x01\x02')
        struct.pack_into('<H', raw, pos + 10, 93)
        with self.assertRaisesRegex(ResourceLimit, 'stored or deflated'):
            docx_limits.preflight(bytes(raw))

    def test_budget_backstop_rejects_nonstandard_method_even_without_preflight(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as z: z.writestr('word/document.xml', '<document/>')
        with zipfile.ZipFile(io.BytesIO(stream.getvalue())) as z:
            z.infolist()[0].compress_type = zipfile.ZIP_LZMA
            with self.assertRaisesRegex(ResourceLimit, 'stored or deflated'):
                docx_limits.XMLBudget(z)

    def test_stored_and_deflated_packages_remain_accepted(self):
        manifest = self.make_book(); file = self.path('book.docx'); make_docx(file, book_lines())
        original = Path(file).read_bytes()
        for method in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            stream = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(original)) as src, zipfile.ZipFile(stream, 'w', compression=method) as dst:
                for info in src.infolist(): dst.writestr(info.filename, src.read(info.filename))
            Path(file).write_bytes(stream.getvalue())
            self.assertPass(run_check(manifest, file))


class PublicationFreshness(BookTestCase):
    open_window = test_gui_logic.GuiLogic.open_window
    finish = test_gui_logic.GuiLogic.finish
    run_check_now = test_gui_logic.GuiLogic.run_check_now

    def files(self):
        manifest = self.make_book()
        book = self.write_paragraphs('book.txt', book_lines())
        return manifest, book

    def test_cli_refuses_each_input_changed_after_caller_check(self):
        real = saving.save_report
        for which in ('manifest.json', 'sources/ch1.txt', 'book.txt'):
            for overwrite in (False, True):
                with self.subTest(input=which, overwrite=overwrite):
                    manifest, book = self.files()
                    report = self.path('report.txt')
                    if Path(report).exists(): Path(report).unlink()
                    if overwrite: Path(report).write_text('old report')
                    def change(*args, **kw):
                        with open(self.path(which), 'a', encoding='utf8') as f: f.write('changed')
                        return real(*args, **kw)
                    with mock.patch.object(saving, 'save_report', side_effect=change):
                        code, _, err = run_cli(manifest, book, '--save-report', report,
                                               *(['--overwrite-report'] if overwrite else []))
                    self.assertEqual(code, 2); self.assertIn('REPORT NOT SAVED', err)
                    if overwrite: self.assertEqual(Path(report).read_text(), 'old report')
                    else: self.assertFalse(Path(report).exists())
                    self.assertFalse(list(Path(self.dir).glob('*.tmp')))

    def test_gui_refuses_each_input_changed_after_caller_check(self):
        real = gui.save_report
        for which in ('manifest.json', 'sources/ch1.txt', 'book.txt'):
            for overwrite in (False, True):
                with self.subTest(input=which, overwrite=overwrite):
                    manifest, book = self.files()
                    m, b, cmd = self.open_window(); m.set(manifest); b.set(book)
                    self.run_check_now(cmd)
                    report = self.path('report.txt')
                    if Path(report).exists(): Path(report).unlink()
                    if overwrite: Path(report).write_text('old report')
                    self.tk.filedialog.asksaveasfilename.return_value = report
                    self.tk.messagebox.askyesno.return_value = True
                    def change(*args, **kw):
                        with open(self.path(which), 'a', encoding='utf8') as f: f.write('changed')
                        return real(*args, **kw)
                    with mock.patch.object(gui, 'save_report', side_effect=change): cmd['Save report...']()
                    self.tk.messagebox.showerror.assert_called_once()
                    self.tk.messagebox.showinfo.assert_not_called()
                    if overwrite: self.assertEqual(Path(report).read_text(), 'old report')
                    else: self.assertFalse(Path(report).exists())

    def test_change_while_writing_discards_unpublished_report(self):
        # Exercise POSIX-style optimistic revalidation on this Windows host too.
        real = saving._write
        for overwrite in (False, True):
            manifest, book = self.files(); result = run_check(manifest, book)
            report = self.path('report.txt')
            if overwrite: Path(report).write_text('old report')
            def change(fd, data):
                real(fd, data)
                self.assertEqual(Path(report).exists(), overwrite)
                Path(book).write_text('changed after write')
            with mock.patch.object(saving, '_hold_windows_inputs'), mock.patch.object(saving, '_write', change):
                with self.assertRaisesRegex(ReportSaveError, 'input changed'):
                    save_report('report', report, result.protected_paths(), overwrite=overwrite,
                                expected_inputs=[(r.path,r.sha256) for r in result.inputs])
            if overwrite: self.assertEqual(Path(report).read_text(), 'old report')
            else: self.assertFalse(Path(report).exists())
            self.assertFalse(list(Path(self.dir).glob('*.tmp')))

    @skipUnless(os.name == 'nt', 'Windows input locks')
    def test_actual_input_write_and_replace_denied_through_publication(self):
        manifest, book = self.files(); result = run_check(manifest, book)
        real = saving._write; blocked = []
        def attack(fd, data):
            real(fd, data)
            with self.assertRaises(PermissionError):
                os.rename(self.path('sources'), self.path('moved-sources'))
            for record in result.inputs:
                for action in (lambda: Path(record.path).write_text('changed'),
                               lambda: os.rename(record.path, record.path + '.moved')):
                    with self.assertRaises(PermissionError): action()
                    blocked.append(1)
        with mock.patch.object(saving, '_write', attack):
            save_report('report', self.path('report.txt'), result.protected_paths(),
                        expected_inputs=[(r.path,r.sha256) for r in result.inputs])
        self.assertEqual(len(blocked), 2 * len(result.inputs))
        self.assertEqual(Path(self.path('report.txt')).read_text(), 'report')
        # Handles must close after publication.
        Path(book).write_text('later edit')

    def test_new_target_arriving_before_publication_is_never_overwritten(self):
        real = saving._write; target = self.path('report.txt')
        def race(fd, data):
            real(fd, data); Path(target).write_text('arrived')
        with mock.patch.object(saving, '_write', race), self.assertRaises(ReportSaveError):
            save_report('report', target, [])
        self.assertEqual(Path(target).read_text(), 'arrived')
        self.assertFalse(list(Path(self.dir).glob('*.tmp')))


class PosixAclBoundary(BookTestCase):
    def test_unsupported_native_acl_platforms_fail_closed(self):
        for platform in ('darwin', 'freebsd14', 'openbsd7', 'aix'):
            with mock.patch.object(sys, 'platform', platform):
                with self.assertRaisesRegex(OSError, 'ACL platform'):
                    PinnedDirectory._linux_acl_model(123)

    def test_unknown_filesystems_fail_closed_despite_empty_xattrs(self):
        import ctypes
        for filesystem, accepted in [(0x6969,False), (0x65735546,False), (0x794c7630,False),
                                     (0xEF53,True),(0x58465342,True),(0x9123683E,True),(0x01021994,True)]:
            def query(fd, pointer):
                ctypes.cast(pointer, ctypes.POINTER(ctypes.c_long))[0] = filesystem
                return 0
            lib = mock.MagicMock(); lib.fstatfs.side_effect = query
            with mock.patch.object(sys, 'platform', 'linux'), mock.patch.object(ctypes, 'CDLL', return_value=lib):
                if accepted: PinnedDirectory._linux_acl_model(123)
                else:
                    with self.assertRaisesRegex(OSError, 'ACL model'):
                        PinnedDirectory._linux_acl_model(123)
