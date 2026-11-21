"""GUI wiring tested with a stand-in for Tkinter (no window is drawn).

This checks the Run check / Save report logic, including the background
check thread, only. It does not prove how the window looks or behaves on a
real Windows desktop.
"""

import os
import sys
import threading
import time
import unittest
from unittest import mock

from .helpers import CHAPTERS, BookTestCase, book_lines, tree_snapshot


class FakeVar:
    def __init__(self, value=""):
        self.value, self.callbacks = value, []

    def get(self):
        return self.value

    def set(self, value):
        self.value = value
        for cb in self.callbacks:
            cb()

    def trace_add(self, _mode, cb):
        self.callbacks.append(cb)


class GuiLogic(BookTestCase):
    def open_window(self):
        tk = mock.MagicMock()
        tk.TclError = RuntimeError
        self.vars, self.buttons, self.pending = [], {}, []

        def string_var(value=""):
            v = FakeVar(value)
            self.vars.append(v)
            return v

        def button(*_a, **kw):
            b = mock.MagicMock()
            self.buttons[kw["text"]] = b
            return b

        tk.StringVar.side_effect = string_var
        tk.Button.side_effect = button
        tk.ttk.Button.side_effect = button        # the window uses themed (ttk) buttons
        # root.after(ms, fn) only queues fn; finish() runs the queue like Tk's event loop.
        tk.Tk.return_value.after.side_effect = lambda _ms, fn, *a: self.pending.append(fn)
        self.watchers = []
        self.box = mock.MagicMock()
        scrolled = mock.MagicMock()
        scrolled.ScrolledText.return_value = self.box
        modules = {"tkinter": tk, "tkinter.filedialog": tk.filedialog,
                   "tkinter.messagebox": tk.messagebox, "tkinter.scrolledtext": scrolled}
        with mock.patch.dict(sys.modules, modules):
            from publishing_checker import gui
            self.assertEqual(gui.main(), 0)
        self.tk = tk
        manifest_var, manuscript_var = self.vars[0], self.vars[1]
        cmd = {name: b.configure.call_args_list[-1].kwargs["command"]
               for name, b in self.buttons.items() if b.configure.call_args_list
               and "command" in b.configure.call_args_list[-1].kwargs}
        return manifest_var, manuscript_var, cmd

    def finish(self, timeout=30):
        """Run queued root.after callbacks until the background check has reported.
        The periodic file watcher is set aside (see run_watchers)."""
        deadline = time.monotonic() + timeout
        while self.pending:
            self.assertLess(time.monotonic(), deadline, "check did not finish")
            fn = self.pending.pop(0)
            if getattr(fn, "__name__", "") == "watch":
                self.watchers.append(fn)
                continue
            fn()
            if self.pending:
                time.sleep(0.005)

    def run_watchers(self):
        watchers, self.watchers = self.watchers, []
        for fn in watchers:
            fn()
        self.finish()

    def close_window(self):
        protocol = self.tk.Tk.return_value.protocol
        name, handler = protocol.call_args.args
        self.assertEqual(name, "WM_DELETE_WINDOW")
        handler()

    def shown_text(self):
        return self.box.insert.call_args.args[1]

    def status(self):
        return self.vars[2].get()

    def run_check_now(self, cmd):
        cmd["Run check"]()
        self.finish()

    def test_run_and_save(self):
        manifest = self.make_book()
        book = self.write_paragraphs("book.txt", book_lines())
        m, b, cmd = self.open_window()
        m.set(manifest)
        b.set(book)
        before = tree_snapshot(self.dir)
        self.run_check_now(cmd)
        self.assertIn("RESULT: PASS", self.shown_text())
        self.assertTrue(self.status().startswith("Result: PASS - supported text matches"))
        self.assertEqual(tree_snapshot(self.dir), before)          # running writes nothing

        # Saving over an input is refused even though the dialog "confirmed" it.
        self.tk.filedialog.asksaveasfilename.return_value = os.path.join(self.dir, "sources", "ch1.txt")
        cmd["Save report..."]()
        self.tk.messagebox.showerror.assert_called_once()
        self.assertEqual(tree_snapshot(self.dir), before)

        # The save dialog starts next to the manuscript, named after it.
        kwargs = self.tk.filedialog.asksaveasfilename.call_args.kwargs
        self.assertEqual(kwargs["initialdir"], self.dir)
        self.assertEqual(kwargs["initialfile"], "book - check report.txt")

        target = os.path.join(self.dir, "report.txt")
        self.tk.filedialog.asksaveasfilename.return_value = target
        cmd["Save report..."]()
        with open(target, encoding="utf-8") as fh:
            self.assertIn("RESULT: PASS", fh.read())

    def test_cancelling_the_save_dialog_writes_nothing(self):
        manifest = self.make_book()
        m, b, cmd = self.open_window()
        m.set(manifest)
        b.set(self.write_paragraphs("book.txt", book_lines()))
        self.run_check_now(cmd)
        before = tree_snapshot(self.dir)
        self.tk.filedialog.asksaveasfilename.return_value = ""      # user pressed Cancel
        cmd["Save report..."]()
        self.assertEqual(tree_snapshot(self.dir), before)
        self.tk.messagebox.showerror.assert_not_called()
        self.tk.messagebox.showinfo.assert_not_called()

    def test_report_text_can_be_copied(self):
        # Clicking the read-only report gives it focus, so Ctrl+C copies a selection.
        self.open_window()
        events = [c.args[0] for c in self.box.bind.call_args_list]
        self.assertIn("<Button-1>", events)
        self.box.configure.assert_any_call(state="disabled")

    def test_changing_files_disables_save(self):
        manifest = self.make_book()
        m, b, cmd = self.open_window()
        m.set(manifest)
        b.set(self.write_paragraphs("book.txt", book_lines()))
        self.run_check_now(cmd)
        save = self.buttons["Save report..."]
        save.configure.assert_called_with(state="normal")
        b.set(self.write_paragraphs("other.txt", book_lines()[:-1]))
        save.configure.assert_called_with(state="disabled")

    def test_invalid_input_then_valid_check(self):
        manifest = self.make_book()
        m, b, cmd = self.open_window()
        m.set(os.path.join(self.dir, "nope.json"))
        b.set(os.path.join(self.dir, "nope.txt"))
        self.run_check_now(cmd)
        self.assertIn("RESULT: ERROR", self.shown_text())
        self.assertEqual(self.status(), "Result: ERROR - CHECK INCOMPLETE")
        m.set(manifest)
        b.set(self.write_paragraphs("book.txt", book_lines()))
        self.run_check_now(cmd)
        self.assertIn("RESULT: PASS", self.shown_text())
        self.assertTrue(self.status().startswith("Result: PASS - supported text matches"))
        self.buttons["Run check"].configure.assert_called_with(state="normal")

    def slow_check(self, seconds):
        from publishing_checker import gui
        real = gui.run_check
        started = threading.Event()

        def slow(*args):
            started.set()
            time.sleep(seconds)
            return real(*args)
        return mock.patch.object(gui, "run_check", side_effect=slow), started

    def test_window_stays_responsive_during_a_long_check(self):
        # Regression: the check used to run on the window's own thread, freezing it
        # ("Not responding" on Windows) for the whole check (~12 s for a heavily
        # edited 300,000-word book in tools/benchmark-style tests).
        manifest = self.make_book()
        m, b, cmd = self.open_window()
        m.set(manifest)
        b.set(self.write_paragraphs("book.txt", book_lines()))
        patch, started = self.slow_check(1.0)
        with patch:
            t0 = time.perf_counter()
            cmd["Run check"]()
            self.assertLess(time.perf_counter() - t0, 0.5)          # returned to the event loop at once
            self.assertTrue(started.wait(5))
            self.assertTrue(self.status().startswith("Checking"))
            self.buttons["Run check"].configure.assert_called_with(state="disabled")
            cmd["Run check"]()                                       # a second click is ignored
            self.finish()
        self.assertIn("RESULT: PASS", self.shown_text())
        self.buttons["Run check"].configure.assert_called_with(state="normal")

    def test_files_changed_while_checking_cannot_be_saved(self):
        manifest = self.make_book()
        m, b, cmd = self.open_window()
        m.set(manifest)
        b.set(self.write_paragraphs("book.txt", book_lines()))
        patch, started = self.slow_check(0.5)
        with patch:
            cmd["Run check"]()
            self.assertTrue(started.wait(5))
            b.set(self.write_paragraphs("other.txt", book_lines()[:-1]))
            self.finish()
        self.assertEqual(self.status(), "Files changed while checking - click Run check again.")
        save = self.buttons["Save report..."]
        self.assertNotIn(mock.call(state="normal"), save.configure.call_args_list)

    def test_unexpected_failure_is_shown_as_error(self):
        from publishing_checker import gui
        manifest = self.make_book()
        m, b, cmd = self.open_window()
        m.set(manifest)
        b.set(self.write_paragraphs("book.txt", book_lines()))
        with mock.patch.object(gui, "run_check", side_effect=RuntimeError("boom")):
            self.run_check_now(cmd)
        self.assertIn("NOT a pass", self.shown_text())
        self.assertEqual(self.status(), "ERROR - CHECK INCOMPLETE")
        self.buttons["Run check"].configure.assert_called_with(state="normal")

    def test_paths_with_spaces_and_non_ascii_characters(self):
        folder = os.path.join(self.dir, "Mes livres – été 2026", "Ébauche final")
        os.makedirs(folder)
        manifest = self.make_book()
        os.rename(self.path("sources"), os.path.join(folder, "sources"))
        os.rename(manifest, os.path.join(folder, "manifest – livre.json"))
        manifest = os.path.join(folder, "manifest – livre.json")
        book = os.path.join(folder, "Le Phare – manuscrit.txt")
        with open(book, "w", encoding="utf-8") as fh:
            fh.write("\n\n".join(book_lines()) + "\n")
        m, b, cmd = self.open_window()
        m.set(manifest)
        b.set(book)
        self.run_check_now(cmd)
        self.assertIn("RESULT: PASS", self.shown_text())
        self.tk.filedialog.asksaveasfilename.return_value = os.path.join(folder, "rapport – été.txt")
        cmd["Save report..."]()
        kwargs = self.tk.filedialog.asksaveasfilename.call_args.kwargs
        self.assertEqual(kwargs["initialfile"], "Le Phare – manuscrit - check report.txt")
        with open(os.path.join(folder, "rapport – été.txt"), encoding="utf-8") as fh:
            self.assertIn("Le Phare – manuscrit.txt", fh.read())

    # ---------------------------------------------- inputs changed on disk
    def checked_window(self):
        manifest = self.make_book()
        m, b, cmd = self.open_window()
        m.set(manifest)
        b.set(self.write_paragraphs("book.txt", book_lines()))
        self.run_check_now(cmd)
        self.assertTrue(self.status().startswith("Result: PASS"))
        return cmd

    def test_manuscript_edited_after_check_is_flagged_by_watcher(self):
        cmd = self.checked_window()
        with open(self.path("book.txt"), "a", encoding="utf-8") as fh:
            fh.write("\nA paragraph added after the check.\n")
        self.run_watchers()
        self.assertTrue(self.status().startswith("Input files changed after this check"))
        self.buttons["Save report..."].configure.assert_called_with(state="disabled")
        before = tree_snapshot(self.dir)
        cmd["Save report..."]()                     # nothing current to save
        self.assertEqual(tree_snapshot(self.dir), before)

    def test_source_edited_after_check_blocks_save_even_if_size_and_time_unchanged(self):
        # The watcher only compares size and time; saving re-checks SHA-256.
        cmd = self.checked_window()
        src = self.path("sources", "ch2.txt")
        st = os.stat(src)
        with open(src, encoding="utf-8") as fh:
            text = fh.read()
        with open(src, "w", encoding="utf-8", newline="") as fh:
            fh.write(text.replace("noon", "dawn"))   # same length
        os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns))
        before = tree_snapshot(self.dir)
        self.tk.filedialog.asksaveasfilename.return_value = self.path("report.txt")
        cmd["Save report..."]()
        self.tk.messagebox.showerror.assert_called_once()
        self.assertIn("ch2.txt", self.tk.messagebox.showerror.call_args.args[1])
        self.tk.filedialog.asksaveasfilename.assert_not_called()
        self.assertEqual(tree_snapshot(self.dir), before)
        self.assertTrue(self.status().startswith("Input files changed after this check"))

    def test_file_edited_while_save_dialog_is_open(self):
        cmd = self.checked_window()
        target = self.path("report.txt")

        def dialog(**_kw):
            with open(self.path("book.txt"), "a", encoding="utf-8") as fh:
                fh.write("\nEdited while the dialog was open.\n")
            return target
        self.tk.filedialog.asksaveasfilename.side_effect = dialog
        cmd["Save report..."]()
        self.assertFalse(os.path.exists(target))
        self.tk.messagebox.showerror.assert_called_once()

    def test_file_edited_during_check_gives_error(self):
        from publishing_checker import check
        manifest = self.make_book()
        m, b, cmd = self.open_window()
        m.set(manifest)
        b.set(self.write_paragraphs("book.txt", book_lines()))
        real = check.read_document

        def read_then_edit(path, *args, **kw):
            result = real(path, *args, **kw)
            if path.endswith("book.txt"):            # after the last read, a source is edited
                with open(self.path("sources", "ch1.txt"), "a", encoding="utf-8") as fh:
                    fh.write("\nLate edit.\n")
            return result
        with mock.patch.object(check, "read_document", side_effect=read_then_edit):
            self.run_check_now(cmd)
        self.assertEqual(self.status(), "Result: ERROR - CHECK INCOMPLETE")
        self.assertIn("Input changed during the check", self.shown_text())
        self.assertIn("sources/ch1.txt", self.shown_text())

    # ------------------------------------------------------------ closing
    def test_closing_during_a_check(self):
        manifest = self.make_book()
        m, b, cmd = self.open_window()
        m.set(manifest)
        b.set(self.write_paragraphs("book.txt", book_lines()))
        patch, started = self.slow_check(0.5)
        with patch:
            cmd["Run check"]()
            self.assertTrue(started.wait(5))
            self.close_window()
            self.tk.Tk.return_value.destroy.assert_called_once()
            # Regression: pending timers are cancelled, so none fires after the window is gone.
            self.tk.Tk.return_value.after_cancel.assert_called()
            # ...including the progress bar's own Tcl timer (1.5.0 printed "application has been destroyed").
            self.tk.ttk.Progressbar.return_value.stop.assert_called()
            inserts = self.box.insert.call_count
            for worker in [t for t in threading.enumerate() if t.name == "publishing-check"]:
                worker.join(30)                       # the worker finishes after the close (not a fixed sleep: busy PCs are slow)
            self.finish()
        self.assertEqual(self.box.insert.call_count, inserts)   # its result was discarded
        self.assertEqual(self.pending, [])


    # ------------------------------------------- banner, navigator, marks
    def window_of(self, cmd):
        return cmd["Run check"].__self__

    def changed_book(self):
        lines = book_lines()
        changed = CHAPTERS[1][1][0]
        lines[lines.index(changed)] = changed.replace("noon", "dawn")
        return self.write_paragraphs("book.txt", lines)

    def test_banner_navigator_and_marks_follow_the_result(self):
        manifest = self.make_book()
        m, b, cmd = self.open_window()
        win = self.window_of(cmd)
        self.assertEqual(win.banner_title_var.get(), "Ready to check")
        m.set(manifest)
        b.set(self.changed_book())
        self.run_check_now(cmd)
        self.assertTrue(win.banner_title_var.get().startswith("\u2717  DIFFERENCES FOUND"))
        self.assertIn("1 difference (1 in a protected chapter)", win.banner_detail_var.get())
        labels = [c.kwargs["text"] for c in win.nav.insert.call_args_list]
        self.assertIn("Differences (1)", labels)
        self.assertTrue(any("[D1] PROTECTED CHAPTER - Changed passage" in label for label in labels))
        self.assertTrue(any(label.startswith("Chapters (3, 1 with problems)") for label in labels))
        tags = [c.args[0] for c in self.box.tag_add.call_args_list]
        self.assertIn("changed-expected", tags)
        self.assertIn("changed-actual", tags)
        self.assertIn("result-differences", tags)
        win.file_menu.entryconfigure.assert_called_with("Save report...", state="normal")

    def test_pass_banner_and_stale_banner(self):
        cmd = self.checked_window()
        win = self.window_of(cmd)
        self.assertTrue(win.banner_title_var.get().startswith("\u2713  PASS \u2014"))
        with open(self.path("book.txt"), "a", encoding="utf-8") as fh:
            fh.write("\nAdded after the check.\n")
        self.run_watchers()
        self.assertTrue(win.banner_title_var.get().startswith("\u21bb  Out of date"))
        win.file_menu.entryconfigure.assert_called_with("Save report...", state="disabled")

    def test_unexpected_failure_banner_is_not_a_pass(self):
        from publishing_checker import gui
        manifest = self.make_book()
        m, b, cmd = self.open_window()
        m.set(manifest)
        b.set(self.write_paragraphs("book.txt", book_lines()))
        with mock.patch.object(gui, "run_check", side_effect=RuntimeError("boom")):
            self.run_check_now(cmd)
        self.assertIn("this is not a pass", self.window_of(cmd).banner_title_var.get())

    def test_copy_report_copies_the_whole_shown_report(self):
        cmd = self.checked_window()
        win = self.window_of(cmd)
        win.copy_report()
        root = self.tk.Tk.return_value
        root.clipboard_clear.assert_called()
        root.clipboard_append.assert_called_with(win.shown)
        self.assertEqual(win.shown, self.shown_text())
        self.assertIn("RESULT: PASS", win.shown)

    def test_jump_scrolls_to_the_line_and_marks_it(self):
        cmd = self.checked_window()
        win = self.window_of(cmd)
        win.jump(12)
        self.box.see.assert_called_with("12.0")
        self.box.tag_add.assert_called_with("current", "12.0", "12.end")

    def test_example_loads_and_runs_without_changing_it(self):
        from publishing_checker import gui
        before = tree_snapshot(gui.EXAMPLE_DIR)
        m, b, cmd = self.open_window()
        self.window_of(cmd).load_example()
        self.assertEqual(os.path.basename(m.get()), "manifest.json")
        self.assertEqual(os.path.basename(b.get()), "assembled_with_problems.txt")
        self.run_check_now(cmd)
        self.assertIn("RESULT: DIFFERENCES", self.shown_text())
        self.assertEqual(self.shown_text().count("\n[D"), 4)
        self.assertEqual(tree_snapshot(gui.EXAMPLE_DIR), before)

    def test_keyboard_shortcuts_are_bound(self):
        self.open_window()
        bound = {c.args[0] for c in self.tk.Tk.return_value.bind.call_args_list}
        self.assertLessEqual({"<F5>", "<Control-s>", "<Control-f>", "<F3>", "<Control-plus>"}, bound)


    # ------------------------------------------------- welcome and book map
    def test_welcome_screen_before_any_check(self):
        m, b, cmd = self.open_window()
        win = self.window_of(cmd)
        texts = " ".join(c.args[1] for c in self.box.insert.call_args_list if len(c.args) > 1)
        self.assertIn("Welcome to Publishing Checker", texts)
        self.assertIn("The Lighthouse Keeper", texts)
        self.assertEqual(len(win.welcome_buttons), 3)
        win.copy_report()                                   # nothing to copy yet
        self.tk.Tk.return_value.clipboard_append.assert_not_called()
        self.assertEqual(win.hint_var.get(), "Nothing to copy yet.")

    def test_book_map_shows_each_chapter_and_jumps_to_it(self):
        manifest = self.make_book()
        m, b, cmd = self.open_window()
        win = self.window_of(cmd)
        m.set(manifest)
        b.set(self.changed_book())
        self.run_check_now(cmd)
        self.assertTrue(win.map_visible)
        self.assertEqual([e.status for e in win.map_entries], ["ok", "attention", "ok"])
        self.assertIn("[PROTECTED]", win.map_entries[1].label)
        left, right = win.map_layout[1]
        win.book_map_click((left + right) / 2)
        line = win.map_entries[1].line
        self.box.see.assert_called_with(f"{line}.0")
        self.assertTrue(self.shown_text().split("\n")[line - 1].startswith("[D1] "))
        win.book_map_hover((left + right) / 2)
        self.assertIn("Chapter 2", win.hint_var.get())
        win.book_map_hover(None)
        self.assertIn("F5 run check", win.hint_var.get())
        # A non-report view (a check running) hides the map again.
        win.show("Checking...")
        self.assertFalse(win.map_visible)


    def test_comparison_card_shows_the_selected_difference(self):
        manifest = self.make_book()
        m, b, cmd = self.open_window()
        win = self.window_of(cmd)
        m.set(manifest)
        b.set(self.changed_book())
        self.run_check_now(cmd)
        self.assertFalse(win.compare_visible)
        card = self.tk.Text.return_value                  # both sides (stand-in widgets are shared)
        card.insert.reset_mock()
        finding_line = win.map_entries[1].line
        win.jump(finding_line)
        self.assertTrue(win.compare_visible)
        self.assertTrue(win.compare_title_var.get().startswith("[D1] "))
        pieces = [(c.args[1], c.args[2]) for c in card.insert.call_args_list]
        self.assertIn(("noon", ("changed",)), pieces)
        self.assertIn(("dawn", ("changed",)), pieces)
        win.jump(1)                                        # not a difference: the card hides
        self.assertFalse(win.compare_visible)
        win.jump(finding_line)
        win.show("Checking...")                            # a new view hides it too
        self.assertFalse(win.compare_visible)


if __name__ == "__main__":
    unittest.main()
