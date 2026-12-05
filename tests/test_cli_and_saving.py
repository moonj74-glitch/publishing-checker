"""Command line, report saving and file safety."""

import contextlib
import io
import os
import unittest
from unittest import mock

from publishing_checker import cli
from publishing_checker.check import run_check
from publishing_checker.report import render
from publishing_checker.saving import ReportSaveError, save_report

from .helpers import BookTestCase, book_lines, tree_snapshot

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(REPO, "example")


def run_cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(list(args))
        except SystemExit as exc:  # argparse usage errors
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class Cli(BookTestCase):
    def setUp(self):
        super().setUp()
        self.manifest = self.make_book()
        self.good = self.write_paragraphs("good.txt", book_lines())
        lines = book_lines()
        lines[2] = "The ferry was early."
        self.bad = self.write_paragraphs("bad.txt", lines)

    def test_exit_codes(self):
        self.assertEqual(run_cli(self.manifest, self.good)[0], 0)
        self.assertEqual(run_cli(self.manifest, self.bad)[0], 1)
        self.assertEqual(run_cli(self.manifest, self.path("missing.txt"))[0], 2)
        self.assertEqual(run_cli(self.manifest)[0], 2)                       # usage error
        self.assertEqual(run_cli("--overwrite-report", self.manifest, self.good)[0], 2)

    def test_unexpected_crash_exits_2_not_pass_or_differences(self):
        from unittest import mock
        with mock.patch("publishing_checker.check.run_check", side_effect=RuntimeError("boom")):
            code, out, err = run_cli(self.manifest, self.good)
        self.assertEqual(code, 2)
        self.assertIn("NOT a pass", err)

    def test_default_run_writes_nothing_and_changes_no_input(self):
        before = tree_snapshot(self.dir)
        code, out, _ = run_cli(self.manifest, self.bad)
        self.assertEqual(code, 1)
        self.assertIn("RESULT: DIFFERENCES", out)
        self.assertEqual(tree_snapshot(self.dir), before)

    def test_report_is_deterministic(self):
        self.assertEqual(run_cli(self.manifest, self.bad)[1], run_cli(self.manifest, self.bad)[1])

    def test_save_report_creates_new_file(self):
        target = self.path("report.txt")
        code, out, err = run_cli(self.manifest, self.bad, "--save-report", target)
        self.assertEqual(code, 1)
        with open(target, encoding="utf-8") as fh:
            self.assertEqual(fh.read().replace(os.linesep, "\n"), out)
        self.assertIn("Report saved", err)

    def test_save_report_refuses_existing_file_by_default(self):
        target = self.write_text("report.txt", "keep me")
        code, _, err = run_cli(self.manifest, self.good, "--save-report", target)
        self.assertEqual(code, 2)
        self.assertIn("REPORT NOT SAVED", err)
        with open(target, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "keep me")
        code, _, _ = run_cli(self.manifest, self.good, "--save-report", target, "--overwrite-report")
        self.assertEqual(code, 0)
        with open(target, encoding="utf-8") as fh:
            self.assertIn("RESULT: PASS", fh.read())

    def test_report_can_never_replace_an_input(self):
        before = tree_snapshot(self.dir)
        targets = [self.manifest, self.good, self.path("sources", "ch1.txt"),
                   self.path("sources", "..", "sources", "ch2.txt")]
        for target in targets:
            for extra in ([], ["--overwrite-report"]):
                with self.subTest(target=target, extra=extra):
                    code, _, err = run_cli(self.manifest, self.good, "--save-report", target, *extra)
                    self.assertEqual(code, 2)
                    self.assertIn("REPORT NOT SAVED", err)
        self.assertEqual(tree_snapshot(self.dir), before)

    @unittest.skipUnless(hasattr(os, "symlink"), "symlinks unavailable")
    def test_report_cannot_replace_input_through_a_link(self):
        link = self.path("link.txt")
        try:
            os.symlink(self.path("sources", "ch1.txt"), link)
        except OSError:
            self.skipTest("cannot create symlinks here")
        before = tree_snapshot(os.path.join(self.dir, "sources"))
        code, _, _ = run_cli(self.manifest, self.good, "--save-report", link, "--overwrite-report")
        self.assertEqual(code, 2)
        self.assertEqual(tree_snapshot(os.path.join(self.dir, "sources")), before)

    def test_report_cannot_replace_input_through_a_hard_link(self):
        link = self.path("hard.txt")
        try:
            os.link(self.path("sources", "ch3.txt"), link)
        except OSError:
            self.skipTest("cannot create hard links here")
        code, _, _ = run_cli(self.manifest, self.good, "--save-report", link, "--overwrite-report")
        self.assertEqual(code, 2)


class UnicodePaths(BookTestCase):
    def test_paths_with_spaces_and_non_ascii_characters(self):
        folder = self.path("Mes livres – été 2026")
        os.makedirs(folder)
        self.make_book()
        os.rename(self.path("sources"), os.path.join(folder, "sources"))
        os.rename(self.path("manifest.json"), os.path.join(folder, "manifest – livre.json"))
        manifest = os.path.join(folder, "manifest – livre.json")
        book = os.path.join(folder, "Le Phare – manuscrit.txt")
        with open(book, "w", encoding="utf-8") as fh:
            fh.write("\n\n".join(book_lines()) + "\n")
        report = os.path.join(folder, "rapport – été.txt")
        code, out, _ = run_cli(manifest, book, "--save-report", report)
        self.assertEqual(code, 0)
        self.assertIn("Le Phare – manuscrit.txt", out)
        with open(report, encoding="utf-8") as fh:
            self.assertIn("RESULT: PASS", fh.read())


class Saving(BookTestCase):
    def test_only_txt_reports(self):
        with self.assertRaises(ReportSaveError):
            save_report("x", self.path("report.docx"), [])
        with self.assertRaises(ReportSaveError):
            save_report("x", self.path("report.json"), [])

    def test_missing_folder(self):
        with self.assertRaises(ReportSaveError):
            save_report("x", self.path("no-such-folder", "r.txt"), [])

    def test_no_overwrite_when_inputs_unknown(self):
        target = self.write_text("maybe-a-source.txt", "precious")
        with self.assertRaises(ReportSaveError):
            save_report("x", target, [], overwrite=True, inputs_known=False)
        with open(target, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "precious")

    def test_unreadable_manifest_blocks_overwrite_via_cli(self):
        bad_manifest = self.write_text("manifest.json", "{ not json")
        source_like = self.write_text("chapter.txt", "precious")
        code, _, _ = run_cli(bad_manifest, source_like, "--save-report",
                             self.write_text("old.txt", "old"), "--overwrite-report")
        self.assertEqual(code, 2)
        with open(self.path("old.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "old")


class ExampleFolder(unittest.TestCase):
    """The documented example gives the documented results."""

    def test_clean_example_passes(self):
        result = run_check(os.path.join(EXAMPLE, "manifest.json"), os.path.join(EXAMPLE, "assembled_clean.docx"))
        self.assertEqual(result.status, "PASS", render(result))

    def test_clean_example_epub_passes(self):
        result = run_check(os.path.join(EXAMPLE, "manifest.json"), os.path.join(EXAMPLE, "assembled_clean.epub"))
        self.assertEqual(result.status, "PASS", render(result))

    def test_clean_example_odt_passes(self):
        result = run_check(os.path.join(EXAMPLE, "manifest.json"), os.path.join(EXAMPLE, "assembled_clean.odt"))
        self.assertEqual(result.status, "PASS", render(result))

    def test_problem_example(self):
        before = tree_snapshot(EXAMPLE)
        result = run_check(os.path.join(EXAMPLE, "manifest.json"),
                           os.path.join(EXAMPLE, "assembled_with_problems.txt"))
        self.assertEqual(result.status, "DIFFERENCES")
        kinds = sorted((f.kind, f.protected) for f in result.findings)
        self.assertEqual(kinds, [("Changed passage", True), ("Duplicated passage", False),
                                 ("Missing passage", False), ("Wrong chapter order", False)])
        self.assertEqual(tree_snapshot(EXAMPLE), before)


class Gui(unittest.TestCase):
    def test_gui_module_imports_without_tkinter(self):
        import publishing_checker.gui  # noqa: F401  (tkinter is imported lazily)

    def test_gui_reports_missing_tkinter(self):
        try:
            import tkinter  # noqa: F401
        except ImportError:
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                from publishing_checker.gui import main
                self.assertEqual(main(), 2)
            self.assertIn("command line", err.getvalue())
        else:
            self.skipTest("tkinter is installed; the window itself is not tested automatically")


if __name__ == "__main__":
    unittest.main()


class AtomicSaving(BookTestCase):
    """A failed save never leaves a damaged or half-written report behind."""

    def test_failed_replace_keeps_the_old_report(self):
        target = self.write_text("report.txt", "old report")
        with mock.patch("publishing_checker.safe_directory.PinnedDirectory.replace",
                        side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(ReportSaveError):
                save_report("new report", target, [], overwrite=True)
        with open(target, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "old report")
        self.assertEqual(sorted(os.listdir(self.dir)), ["report.txt"])     # temporary file removed

    def test_failed_new_save_leaves_no_partial_file(self):
        target = self.path("report.txt")
        def partial_write(fd, data):
            with os.fdopen(os.dup(fd), "wb") as fh:
                fh.write(data[:10])
                raise OSError(28, "No space left on device")
        with mock.patch("publishing_checker.saving._write", side_effect=partial_write):
            with self.assertRaises(ReportSaveError):
                save_report("a long report text", target, [])
        self.assertFalse(os.path.exists(target))

    def test_unwritable_folder_is_a_clear_error(self):
        target = self.write_text("report.txt", "old report")
        with mock.patch("publishing_checker.safe_directory.PinnedDirectory.open_new",
                        side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaises(ReportSaveError) as ctx:
                save_report("new", target, [], overwrite=True)
        self.assertIn("Permission denied", str(ctx.exception))

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_replaced_report_keeps_its_permissions(self):
        target = self.write_text("report.txt", "old")
        os.chmod(target, 0o644)
        save_report("new", target, [], overwrite=True)
        self.assertEqual(os.stat(target).st_mode & 0o777, 0o644)
