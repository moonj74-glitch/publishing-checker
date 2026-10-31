"""Regressions for the independent post-repair security scan."""

import os
from pathlib import Path
from unittest import mock, skipUnless
from xml.etree import ElementTree as ET

from publishing_checker import readers
from publishing_checker.check import run_check
from publishing_checker.limits import ResourceLimit
from publishing_checker.opc import OFFICE_REL
from publishing_checker.saving import ReportSaveError, save_report, target_snapshot
from publishing_checker.safe_directory import PinnedDirectory
from .docx_builder import make_docx, para, W_NS, ROOT_RELS, CONTENT_TYPES, DOC_RELS
from .helpers import BookTestCase, book_lines
from . import test_gui_logic


class PackageSecurity(BookTestCase):
    def check(self, **kwargs):
        manifest = self.make_book()
        path = self.path('assembled.docx')
        make_docx(path, book_lines(), **kwargs)
        return run_check(manifest, path)

    def test_fake_main_relationship_cannot_select_a_matching_decoy(self):
        rels = ROOT_RELS.replace('<Relationship Id=',
            '<Relationship Id="fake" Type="https://example.invalid/officeDocument" Target="decoy.xml"/><Relationship Id=', 1)
        decoy = f'<w:document xmlns:w="{W_NS}"><w:body>' + ''.join(map(para, book_lines())) + '</w:body></w:document>'
        actual = f'<w:document xmlns:w="{W_NS}"><w:body>{para("Different content Word would display")}</w:body></w:document>'
        result = self.check(extra_parts={'_rels/.rels': rels,
            'decoy.xml': decoy, 'word/document.xml': actual})
        self.assertEqual(result.status, 'ERROR')

    def test_main_relationship_must_be_unique_direct_and_internal(self):
        variants = [
            ROOT_RELS.replace('</Relationships>', f'<Relationship Id="second" Type="{OFFICE_REL}officeDocument" Target="other.xml"/></Relationships>'),
            ROOT_RELS.replace('<Relationship Id=', '<wrapper><Relationship Id=').replace('/>\n</Relationships>', '/></wrapper>\n</Relationships>'),
            ROOT_RELS.replace('Target="word/document.xml"', 'TargetMode="External" Target="word/document.xml"'),
            None,
        ]
        for rels in variants:
            with self.subTest(rels=rels):
                self.assertEqual(self.check(extra_parts={'_rels/.rels': rels}).status, 'ERROR')

    def test_wrong_content_type_root_and_multiple_bodies_fail_closed(self):
        variants = [
            {'[Content_Types].xml': CONTENT_TYPES.replace('document.main+xml', 'template.main+xml')},
            {'[Content_Types].xml': None},
            {'word/document.xml': f'<w:other xmlns:w="{W_NS}"><w:body/></w:other>'},
            {'word/document.xml': f'<w:document xmlns:w="{W_NS}"><w:body/><w:body/></w:document>'},
        ]
        for parts in variants:
            with self.subTest(parts=parts):
                self.assertEqual(self.check(extra_parts=parts).status, 'ERROR')

    def test_unknown_styles_relationship_cannot_mask_hidden_styles(self):
        rels = DOC_RELS.replace(OFFICE_REL + 'styles', 'https://example.invalid/relationships/styles')
        self.assertEqual(self.check(doc_rels=rels).status, 'ERROR')

    def test_relationship_targets_cannot_use_ambiguous_uri_paths(self):
        for target in ('../outside.xml', 'word/document.xml#x', 'word%2fdocument.xml', 'C:/doc.xml'):
            with self.subTest(target=target):
                rels = ROOT_RELS.replace('word/document.xml', target)
                self.assertEqual(self.check(extra_parts={'_rels/.rels': rels}).status, 'ERROR')

    def test_graphical_headers_and_footers_cannot_yield_full_pass(self):
        visual = ['<w:drawing/>', '<w:pict/>', '<w:object/>', '<w:sym/>', '<w:contentPart/>',
                  '<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"/>',
                  '<v:textpath xmlns:v="urn:schemas-microsoft-com:vml" string="Uncompared words"/>']
        for kind, root in (('header', 'hdr'), ('footer', 'ftr')):
            rels = DOC_RELS.replace('</Relationships>', f'<Relationship Id="hf" Type="{OFFICE_REL}{kind}" Target="hf.xml"/></Relationships>')
            for body in visual:
                with self.subTest(kind=kind,body=body):
                    result = self.check(doc_rels=rels, extra_parts={'word/hf.xml':
                        f'<w:{root} xmlns:w="{W_NS}"><w:p><w:r>{body}</w:r></w:p></w:{root}>'})
                    self.assertEqual(result.status, 'PASS (LIMITED COVERAGE)')

    def test_linked_subdocuments_and_content_parts_are_errors(self):
        for tag in ('subDoc', 'contentPart'):
            manifest = self.make_book()
            path = self.path('linked.docx')
            make_docx(path, book_lines() + [f'<w:p><w:r><w:{tag}/></w:r></w:p>'])
            self.assertEqual(run_check(manifest,path).status, 'ERROR')

    def test_wide_styles_are_rejected_before_per_reference_work(self):
        for kind in ('paragraph', 'character'):
            root = ET.fromstring(f'<w:styles xmlns:w="{W_NS}"><w:style w:type="{kind}" w:styleId="wide">'
                                 + '<w:name/>' * 4100 + '</w:style></w:styles>')
            with self.subTest(kind=kind), self.assertRaises(ResourceLimit):
                readers._StyleInfo(root)

    def test_style_resolution_uses_compact_cached_records(self):
        class CountedElement(ET.Element):
            calls = 0
            def find(self, *args, **kwargs):
                CountedElement.calls += 1
                return super().find(*args, **kwargs)
        parser = ET.XMLParser(target=ET.TreeBuilder(element_factory=CountedElement))
        root = ET.fromstring(f'<w:styles xmlns:w="{W_NS}"><w:style w:type="paragraph" w:default="1" w:styleId="base">'
                            '<w:rPr><w:vanish/><w:rFonts w:ascii="Symbol"/></w:rPr>'
                            '<w:pPr><w:numPr><w:numId w:val="4"/></w:numPr></w:pPr></w:style></w:styles>', parser=parser)
        info = readers._StyleInfo(root)
        before = CountedElement.calls
        for i in range(5000):
            self.assertTrue(info.paragraph_hidden('unknown' + str(i)))
            self.assertTrue(info.paragraph_numbered('unknown' + str(i)))
            self.assertIn('Symbol', info.symbol_fonts('unknown' + str(i), None))
        self.assertEqual(CountedElement.calls, before)


class SaveConsentSecurity(BookTestCase):
    def test_changed_target_identity_rejects_confirmed_overwrite(self):
        target = self.write_text('report.txt', 'original')
        seen = target_snapshot(target)
        os.rename(target, self.path('original.txt'))
        self.write_text('report.txt', 'new unrelated file')
        with self.assertRaises(ReportSaveError):
            save_report('report', target, [], overwrite=True, expected_target=seen)
        self.assertEqual(Path(target).read_text(), 'new unrelated file')

    def test_changed_target_during_write_is_not_replaced(self):
        from publishing_checker import saving
        target = self.write_text('report.txt', 'original')
        original = saving._write
        def race(fd, data):
            original(fd, data)
            os.rename(target, self.path('original.txt'))
            self.write_text('report.txt', 'arrived later')
        with mock.patch.object(saving, '_write', side_effect=race), self.assertRaises(ReportSaveError):
            save_report('report', target, [], overwrite=True)
        self.assertEqual(Path(target).read_text(), 'arrived later')
        self.assertFalse(any(n.endswith('.tmp') for n in os.listdir(self.dir)))

    @skipUnless(os.name == 'nt', 'Windows permissions')
    def test_file_specific_dacl_is_not_broadened(self):
        import ctypes as c
        from ctypes import wintypes as w
        target = self.write_text('restricted.txt', 'private old report')
        adv, kernel = c.WinDLL('advapi32', use_last_error=True), c.WinDLL('kernel32')
        convert = adv.ConvertStringSecurityDescriptorToSecurityDescriptorW
        convert.argtypes, convert.restype = [w.LPCWSTR, w.DWORD, w.LPVOID, w.LPVOID], w.BOOL
        apply = adv.SetFileSecurityW
        apply.argtypes, apply.restype = [w.LPCWSTR, w.DWORD, w.LPVOID], w.BOOL
        kernel.LocalFree.argtypes = [w.LPVOID]
        descriptor = w.LPVOID()
        # Owner-rights SID restricts the synthetic file without needing a named account.
        self.assertTrue(convert('D:P(A;;FA;;;OW)', 1, c.byref(descriptor), None))
        try:
            self.assertTrue(apply(target, 4 | 0x80000000, descriptor))
        finally:
            kernel.LocalFree(descriptor)
        with PinnedDirectory(self.dir) as directory:
            h = directory.win.open(directory.win.handle, 'restricted.txt', 0x20080)
            try: before = directory.win.security(h)
            finally: directory.win.close(h)
        with self.assertRaisesRegex(ReportSaveError, 'permissions'):
            save_report('new sensitive contents', target, [], overwrite=True)
        self.assertEqual(Path(target).read_text(), 'private old report')
        with PinnedDirectory(self.dir) as directory:
            h = directory.win.open(directory.win.handle, 'restricted.txt', 0x20080)
            try: self.assertEqual(directory.win.security(h), before)
            finally: directory.win.close(h)
        self.assertEqual(os.listdir(self.dir), ['restricted.txt'])

    @skipUnless(os.name == 'nt', 'Windows encryption')
    def test_encrypted_target_is_refused_before_sensitive_write(self):
        from publishing_checker.windows_directory import WindowsDirectory
        target = self.write_text('report.txt', 'old')
        real_info = WindowsDirectory.info
        def encrypted(obj, handle):
            result = real_info(obj, handle)
            result.attrs |= 0x4000
            return result
        with mock.patch.object(WindowsDirectory, 'info', encrypted), self.assertRaisesRegex(ReportSaveError, 'encrypted'):
            save_report('new', target, [], overwrite=True)
        self.assertEqual(Path(target).read_text(), 'old')


class GuiSecurity(BookTestCase):
    open_window = test_gui_logic.GuiLogic.open_window
    finish = test_gui_logic.GuiLogic.finish
    run_check_now = test_gui_logic.GuiLogic.run_check_now

    def ready(self):
        m, b, cmd = self.open_window()
        m.set(self.make_book()); b.set(self.write_paragraphs('book.txt', book_lines()))
        self.run_check_now(cmd)
        self.tk.filedialog.asksaveasfilename.return_value = self.path('report.txt')
        return cmd

    def test_file_created_during_post_dialog_rehash_is_not_overwritten(self):
        from publishing_checker import gui
        cmd = self.ready()
        real, calls = gui.changed_inputs, []
        def changed(result):
            calls.append(1)
            if len(calls) == 2:
                self.write_text('report.txt', 'arrived during rehash')
            return real(result)
        with mock.patch.object(gui, 'changed_inputs', side_effect=changed):
            cmd['Save report...']()
        self.assertEqual(Path(self.path('report.txt')).read_text(), 'arrived during rehash')
        self.tk.messagebox.showerror.assert_called_once()
        self.tk.messagebox.showinfo.assert_not_called()

    def test_declining_explicit_replacement_preserves_existing_file(self):
        cmd = self.ready(); self.write_text('report.txt', 'keep')
        self.tk.messagebox.askyesno.return_value = False
        cmd['Save report...']()
        self.tk.messagebox.askyesno.assert_called_once()
        self.assertEqual(Path(self.path('report.txt')).read_text(), 'keep')

    def test_gui_error_success_and_changed_names_are_escaped(self):
        from publishing_checker import gui
        from types import SimpleNamespace
        attack = 'name\n\x1b\u202e\u2028\ud800'
        cmd = self.ready()
        with mock.patch.object(gui, 'save_report', side_effect=ReportSaveError(attack)):
            cmd['Save report...']()
        message = self.tk.messagebox.showerror.call_args.args[1]
        self.assertNotIn(attack, message); self.assertIn('\\u202E', message)
        with mock.patch.object(gui, 'save_report', return_value=attack):
            cmd['Save report...']()
        self.assertIn('\\u001B', self.tk.messagebox.showinfo.call_args.args[1])
        with mock.patch.object(gui, 'changed_inputs', return_value=[SimpleNamespace(display=attack)]):
            cmd['Save report...']()
        self.assertIn('\\u000A', self.tk.messagebox.showerror.call_args.args[1])
