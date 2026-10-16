"""GUI wiring tested with a stand-in for Tkinter (no window is drawn).

This checks the Run check / Save report logic only. It does not prove how the
window looks or behaves on a real Windows desktop.
"""

import os
import sys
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
        self.vars, self.buttons = [], {}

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

    def shown_text(self):
        return self.box.insert.call_args.args[1]

    def test_run_and_save(self):
        manifest = self.make_book()
        book = self.write_paragraphs("book.txt", book_lines())
        m, b, cmd = self.open_window()
        m.set(manifest)
        b.set(book)
        before = tree_snapshot(self.dir)
        cmd["Run check"]()
        self.assertIn("RESULT: PASS", self.shown_text())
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
        cmd["Run check"]()
        save = self.buttons["Save report..."]
        save.configure.assert_called_with(state="normal")
        b.set(self.write_paragraphs("other.txt", book_lines()[:-1]))
        save.configure.assert_called_with(state="disabled")

    def test_missing_input_shows_error_report(self):
        m, b, cmd = self.open_window()
        m.set(os.path.join(self.dir, "nope.json"))
        b.set(os.path.join(self.dir, "nope.txt"))
        cmd["Run check"]()
        self.assertIn("RESULT: ERROR", self.shown_text())


if __name__ == "__main__":
    unittest.main()
