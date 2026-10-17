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

from .helpers import BookTestCase, book_lines, tree_snapshot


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
        # root.after(ms, fn) only queues fn; finish() runs the queue like Tk's event loop.
        tk.Tk.return_value.after.side_effect = lambda _ms, fn, *a: self.pending.append(fn)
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
        """Run queued root.after callbacks until the background check has reported."""
        deadline = time.monotonic() + timeout
        while self.pending:
            self.assertLess(time.monotonic(), deadline, "check did not finish")
            fn = self.pending.pop(0)
            fn()
            if self.pending:
                time.sleep(0.005)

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
        self.assertEqual(self.status(), "Result: PASS")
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
        self.assertEqual(self.status(), "Result: PASS")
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


if __name__ == "__main__":
    unittest.main()
