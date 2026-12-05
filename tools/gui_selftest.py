"""Automated test of the REAL Publishing Checker window (Tkinter), for Windows or Linux.

    py -3 -B tools\\gui_selftest.py        (Windows, from the project folder)
    python3 -B tools/gui_selftest.py      (Linux/macOS with a display)

It opens the actual window, drives it like a user would, and prints PASS/FAIL
for each item. All files are artificial and live in a temporary folder whose
path contains spaces and non-ASCII characters; the folder is deleted at the
end. Nothing in the project folder is written.

Not covered (needs a person): how the window looks, and the native Windows
file dialogs themselves. Their answers ("this file name", "Cancel") are
supplied by the script instead of clicking the dialogs.
"""

import os
import platform
import shutil
import sys
import tempfile
import threading
import time
import traceback

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import tkinter as tk  # noqa: E402
from tkinter import filedialog, messagebox  # noqa: E402
from tkinter.scrolledtext import ScrolledText  # noqa: E402

from publishing_checker import __version__, check, gui  # noqa: E402
from tests.docx_builder import make_docx_with_notes, note_ref  # noqa: E402
from tests.epub_builder import book_epub  # noqa: E402
from tests.odt_builder import book_odt  # noqa: E402

CHAPTERS = [("Chapter 1: Morning", ["Anna opened the shutters.", "The ferry was late again."]),
            ("Chapter 2: Été", ["« Bonjour », dit-il — à midi.", "She did not answer."])]
RESULTS = []


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def build(folder):
    os.makedirs(os.path.join(folder, "sources"))
    entries = []
    for n, (heading, body) in enumerate(CHAPTERS, start=1):
        write(os.path.join(folder, "sources", f"chapitre {n}.txt"), "\n\n".join(body) + "\n")
        entries.append(f'{{"heading": "{heading}", "source": "sources/chapitre {n}.txt"}}')
    write(os.path.join(folder, "manifest – livre.json"),
          '{"manifest_version": 1, "sources_include_heading": false, "chapters": [%s]}' % ", ".join(entries))
    lines = [x for h, b in CHAPTERS for x in [h] + b]
    write(os.path.join(folder, "Le manuscrit – été.txt"), "\n\n".join(lines) + "\n")
    return os.path.join(folder, "manifest – livre.json"), os.path.join(folder, "Le manuscrit – été.txt")


class Dialogs:
    """Stand-ins for the native dialogs: record calls, return chosen answers."""

    def __init__(self):
        self.save_answer = ""
        self.open_answers = ()
        self.confirm_answer = True
        self.errors, self.infos, self.warnings, self.confirmations = [], [], [], []

    def install(self):
        self._saved = (filedialog.asksaveasfilename, messagebox.showerror,
                       messagebox.showinfo, messagebox.showwarning, messagebox.askyesno,
                       filedialog.askopenfilenames)
        filedialog.asksaveasfilename = lambda **kw: self.save_answer
        filedialog.askopenfilenames = lambda **kw: self.open_answers
        messagebox.showerror = lambda title, msg, **kw: self.errors.append(msg)
        messagebox.showinfo = lambda title, msg, **kw: self.infos.append(msg)
        messagebox.showwarning = lambda title, msg, **kw: self.warnings.append(msg)
        messagebox.askyesno = lambda title, msg, **kw: self.confirmations.append(msg) or self.confirm_answer

    def restore(self):
        (filedialog.asksaveasfilename, messagebox.showerror,
         messagebox.showinfo, messagebox.showwarning, messagebox.askyesno,
         filedialog.askopenfilenames) = self._saved


def new_window():
    root = tk.Tk()
    win = gui.CheckerWindow(root, tk, filedialog, messagebox, ScrolledText)
    root.update()
    return root, win


def pump(root, until, timeout=60.0):
    deadline = time.monotonic() + timeout
    while not until():
        if time.monotonic() > deadline:
            raise AssertionError("timed out waiting for the window")
        root.update()
        time.sleep(0.01)


def run_and_wait(root, win):
    win.run()
    pump(root, lambda: not win.busy)
    root.update()


def report_text(win):
    return win.report_box.get("1.0", "end-1c")


def item(name):
    def deco(fn):
        def wrapper(*args):
            try:
                detail = fn(*args) or ""
                RESULTS.append(("PASS", name, detail))
            except Exception as exc:  # report every failure, keep going
                RESULTS.append(("FAIL", name, f"{exc!r}\n{traceback.format_exc(limit=3)}"))
        return wrapper
    return deco


@item("Real window opens and is mapped")
def t_window(manifest, book, dialogs):
    root, win = new_window()
    try:
        assert root.winfo_ismapped(), "window not mapped"
        assert root.title() == f"Publishing Checker {__version__}", root.title()
        return f"Tk {root.tk.call('info', 'patchlevel')}, window {root.winfo_width()}x{root.winfo_height()}"
    finally:
        win.close()


@item("Invalid input, then valid input")
def t_invalid_then_valid(manifest, book, dialogs):
    root, win = new_window()
    try:
        win.manifest_var.set(manifest + ".missing")
        win.manuscript_var.set(book)
        run_and_wait(root, win)
        assert win.status_var.get() == "Result: ERROR - CHECK INCOMPLETE", win.status_var.get()
        assert "RESULT: ERROR" in report_text(win)
        win.manifest_var.set(manifest)
        run_and_wait(root, win)
        assert win.status_var.get().startswith("Result: PASS - supported text matches"), win.status_var.get()
        assert win.banner_title_var.get().startswith("\u2713  PASS \u2014"), win.banner_title_var.get()
        assert str(win.save_button["state"]) == "normal"
        assert str(win.run_button["state"]) == "normal"
    finally:
        win.close()


@item("Window stays responsive during a long check")
def t_responsive(manifest, book, dialogs):
    root, win = new_window()
    real = gui.run_check

    def slow(*args):
        time.sleep(3.0)
        return real(*args)
    gui.run_check = slow
    try:
        win.manifest_var.set(manifest)
        win.manuscript_var.set(book)
        ticks, timer = [], [None]

        def tick():
            ticks.append(time.perf_counter())
            timer[0] = root.after(20, tick) if win.busy else None
        win.run()
        assert str(win.run_button["state"]) == "disabled"
        assert win.status_var.get().startswith("Checking")
        timer[0] = root.after(20, tick)
        start = time.perf_counter()
        pump(root, lambda: not win.busy)
        gaps = [b - a for a, b in zip(ticks, ticks[1:])]
        worst = max(gaps)
        assert time.perf_counter() - start >= 2.9, "check finished too early"
        assert worst < 0.5, f"event loop blocked for {worst:.2f} s"
        assert win.status_var.get().startswith("Result: PASS")
        return f"3 s check; {len(ticks)} event-loop ticks; longest gap {worst * 1000:.0f} ms"
    finally:
        gui.run_check = real
        if timer[0] is not None:
            root.after_cancel(timer[0])
        win.close()


@item("Report text can be selected and copied with Ctrl+C")
def t_copy(manifest, book, dialogs):
    root, win = new_window()
    try:
        win.manifest_var.set(manifest)
        win.manuscript_var.set(book)
        run_and_wait(root, win)
        box = win.report_box
        root.focus_force()
        box.event_generate("<Button-1>", x=5, y=5)
        root.update()
        # Windows may keep another program in the foreground (focus-stealing
        # protection); Tk still records the widget that holds focus in this window.
        assert box in (root.focus_get(), root.focus_lastfor()), f"focus is on {root.focus_get()}"
        box.tag_add("sel", "1.0", "3.0")
        selected = box.get("sel.first", "sel.last")
        root.clipboard_clear()
        box.event_generate("<Control-c>")
        root.update()
        copied = root.clipboard_get()
        assert copied == selected, f"clipboard {copied!r} != selection {selected!r}"
        assert str(box["state"]) == "disabled", "report became editable"
        box.event_generate("<Key>", keysym="x")   # typing must not change it
        root.update()
        assert report_text(win).startswith("PUBLISHING CHECKER REPORT")
        return f"copied {len(copied)} characters"
    finally:
        win.close()


@item("Save, cancel, overwrite and input protection")
def t_save(manifest, book, dialogs):
    root, win = new_window()
    folder = os.path.dirname(book)
    try:
        win.manifest_var.set(manifest)
        win.manuscript_var.set(book)
        run_and_wait(root, win)
        target = os.path.join(folder, "rapport – été.txt")
        dialogs.save_answer = ""                       # Cancel
        win.save()
        assert not os.path.exists(target) and not dialogs.errors and not dialogs.infos, "cancel wrote something"
        dialogs.save_answer = target                   # a new file
        win.save()
        with open(target, encoding="utf-8") as fh:
            assert "RESULT: PASS" in fh.read()
        assert dialogs.infos, "no confirmation shown"
        write(target, "old report")                    # replace an existing report (dialog confirmed it)
        win.save()
        with open(target, encoding="utf-8") as fh:
            assert "RESULT: PASS" in fh.read(), "existing report not replaced"
        source = os.path.join(folder, "sources", "chapitre 1.txt")
        with open(source, "rb") as fh:
            before = fh.read()
        dialogs.save_answer = source                   # an input file: must be refused
        win.save()
        with open(source, "rb") as fh:
            assert fh.read() == before, "an input file was overwritten"
        assert dialogs.errors and "input file" in dialogs.errors[-1], dialogs.errors
        os.remove(target)
    finally:
        win.close()


@item("Input edited after the check: flagged, saving refused")
def t_changed_after(manifest, book, dialogs):
    root, win = new_window()
    win.WATCH_MS = 200
    try:
        win.manifest_var.set(manifest)
        win.manuscript_var.set(book)
        run_and_wait(root, win)
        with open(book, "rb") as fh:
            original = fh.read()
        with open(book, "ab") as fh:
            fh.write(b"\nAn added paragraph.\n")
        pump(root, lambda: win.status_var.get().startswith("Input files changed"), timeout=10)
        assert str(win.save_button["state"]) == "disabled"
        assert win.banner_title_var.get().startswith("\u21bb  Out of date"), win.banner_title_var.get()
        with open(book, "wb") as fh:
            fh.write(original)
        run_and_wait(root, win)                        # rerun: current again
        assert win.status_var.get().startswith("Result: PASS")
        source = os.path.join(os.path.dirname(book), "sources", "chapitre 2.txt")
        with open(source, "rb") as fh:
            src = fh.read()
        st = os.stat(source)
        with open(source, "wb") as fh:                 # same size and time: only SHA-256 notices
            fh.write(src.replace(b"She", b"Shi"))
        os.utime(source, ns=(st.st_atime_ns, st.st_mtime_ns))
        dialogs.errors.clear()
        dialogs.save_answer = os.path.join(os.path.dirname(book), "never.txt")
        win.save()
        assert dialogs.errors and "chapitre 2.txt" in dialogs.errors[-1], dialogs.errors
        assert not os.path.exists(dialogs.save_answer)
        with open(source, "wb") as fh:
            fh.write(src)
    finally:
        win.close()


@item("Input edited during the check: ERROR, not PASS")
def t_changed_during(manifest, book, dialogs):
    root, win = new_window()
    real = check.read_document
    source = os.path.join(os.path.dirname(book), "sources", "chapitre 1.txt")
    with open(source, "rb") as fh:
        original = fh.read()

    def read_then_edit(path, *args, **kw):
        result = real(path, *args, **kw)
        if path == book:
            with open(source, "ab") as fh:
                fh.write(b"\nLate edit.\n")
        return result
    check.read_document = read_then_edit
    try:
        win.manifest_var.set(manifest)
        win.manuscript_var.set(book)
        run_and_wait(root, win)
        assert win.status_var.get() == "Result: ERROR - CHECK INCOMPLETE", win.status_var.get()
        assert "Input changed during the check" in report_text(win)
    finally:
        check.read_document = real
        with open(source, "wb") as fh:
            fh.write(original)
        win.close()


@item("Selected file changed while checking: report not saveable")
def t_paths_changed(manifest, book, dialogs):
    root, win = new_window()
    real = gui.run_check
    started = threading.Event()

    def slow(*args):
        started.set()
        time.sleep(1.0)
        return real(*args)
    gui.run_check = slow
    try:
        win.manifest_var.set(manifest)
        win.manuscript_var.set(book)
        win.run()
        pump(root, started.is_set, timeout=10)
        win.manuscript_var.set(book + " (other)")
        pump(root, lambda: not win.busy)
        assert win.status_var.get() == "Files changed while checking - click Run check again."
        assert str(win.save_button["state"]) == "disabled"
    finally:
        gui.run_check = real
        win.close()


@item("Closing the window during a check")
def t_close(manifest, book, dialogs):
    root, win = new_window()
    real = gui.run_check
    started, done = threading.Event(), threading.Event()
    errors = []
    old_hook = threading.excepthook
    threading.excepthook = lambda a: errors.append(a.exc_value)

    def slow(*args):
        started.set()
        time.sleep(1.0)
        try:
            return real(*args)
        finally:
            done.set()
    gui.run_check = slow
    try:
        win.manifest_var.set(manifest)
        win.manuscript_var.set(book)
        win.run()
        while not started.is_set():
            root.update()
            time.sleep(0.01)
        win.close()                                    # same handler as the window's X button
        assert win.closing
        try:
            root.winfo_exists()
            raise AssertionError("window still exists")
        except tk.TclError:
            pass                                       # destroyed, as intended
        assert done.wait(10), "worker did not finish"
        time.sleep(0.2)
        assert not errors, f"worker raised: {errors}"
    finally:
        gui.run_check = real
        threading.excepthook = old_hook


@item("Navigator, colour marks and comparison card are exact (emoji included)")
def t_marks_and_navigator(manifest, book, dialogs):
    folder = os.path.join(os.path.dirname(book), "marks \U0001F600 test")
    os.makedirs(os.path.join(folder, "sources"))
    approved = "Smile \U0001F600 at the ferry, said Anna \u2014 at noon."
    write(os.path.join(folder, "sources", "one.txt"), approved + "\n\nThe end.\n")
    write(os.path.join(folder, "m.json"), '{"manifest_version": 1, "sources_include_heading": false, '
          '"chapters": [{"heading": "Chapter \U0001F600", "source": "sources/one.txt"}]}')
    write(os.path.join(folder, "book.txt"), "Chapter \U0001F600\n\n" + approved.replace("noon", "dusk")
          + "\n\nThe end.\n")
    root, win = new_window()
    try:
        win.manifest_var.set(os.path.join(folder, "m.json"))
        win.manuscript_var.set(os.path.join(folder, "book.txt"))
        run_and_wait(root, win)
        box = win.report_box
        marked = {}
        for tag in ("changed-expected", "changed-actual"):
            ranges = box.tag_ranges(tag)
            marked[tag] = [box.get(a, b) for a, b in zip(ranges[0::2], ranges[1::2])]
        assert marked == {"changed-expected": ["[[noon]]"], "changed-actual": ["[[dusk]]"]}, marked
        rows = {win.nav.item(i, "text"): i for g in win.nav.get_children("") for i in win.nav.get_children(g)}
        target = [i for text, i in rows.items() if "[D1]" in text][0]
        line = win.nav_lines[target]
        box.see("1.0")
        win.nav.selection_set(target)
        root.update()
        assert box.bbox(f"{line}.0") is not None, "finding not scrolled into view"
        assert box.get(f"{line}.0", f"{line}.end").startswith("[D1] "), box.get(f"{line}.0", f"{line}.end")
        assert win.compare_visible, "comparison card not shown"
        for key, word in (("expected", "noon"), ("actual", "dusk")):
            card = win.compare_texts[key]
            ranges = card.tag_ranges("changed")
            assert [card.get(a, b) for a, b in zip(ranges[0::2], ranges[1::2])] == [word], key
            assert "\U0001F600" in card.get("1.0", "end"), "emoji lost in the card"
        return (f"marks {marked['changed-expected'][0]} / {marked['changed-actual'][0]}, jump to line {line}, "
                "card noon / dusk")
    finally:
        win.close()


@item("Find, copy report and text size")
def t_find_copy_zoom(manifest, book, dialogs):
    root, win = new_window()
    try:
        win.manifest_var.set(manifest)
        win.manuscript_var.set(book)
        run_and_wait(root, win)
        win.show_find()
        expected = report_text(win).lower().count("sha-256")   # one per input file
        win.find_var.set("sha-256")
        root.update()
        assert expected > 1 and win.find_count_var.get() == f"1 of {expected}", win.find_count_var.get()
        win.find_step(1)
        assert win.find_count_var.get() == f"2 of {expected}", win.find_count_var.get()
        start, end = win.matches[1]
        assert win.report_box.get(start, end) == "SHA-256"
        win.hide_find()
        root.clipboard_clear()
        win.copy_report()
        root.update()
        copied = root.clipboard_get()
        assert copied == report_text(win), "clipboard differs from the report"
        before = str(win.report_box.cget("font"))
        win.zoom(1)
        assert str(win.report_box.cget("font")) != before, "text size did not change"
        win.zoom(0)
        return f"copied {len(copied)} characters"
    finally:
        win.close()


@item("Manifest editor: new manifest, saved safely, then checked")
def t_manifest_editor(manifest, book, dialogs):
    folder = os.path.dirname(book)
    sources = [os.path.join(folder, "sources", f"chapitre {n}.txt") for n in (2, 1)]
    target = os.path.join(folder, "made – manifest.json")
    root, win = new_window()
    try:
        win.manuscript_var.set(book)
        win.open_manifest_editor(False)
        editor = win.editor
        dialogs.open_answers = tuple(sources)          # chosen out of order on purpose
        editor.add_files()
        root.update()
        chapters = [(os.path.basename(c.source), c.heading) for c in editor.draft.chapters]
        assert chapters == [("chapitre 1.txt", "Chapter 1: Morning"), ("chapitre 2.txt", "Chapter 2: Été")], chapters
        with open(sources[0], "rb") as fh:
            original = fh.read()
        dialogs.errors.clear()
        dialogs.save_answer = sources[0]                # a chapter file: must be refused
        editor.save()
        with open(sources[0], "rb") as fh:
            assert fh.read() == original, "a chapter file was overwritten"
        assert dialogs.errors, "no error for saving over a chapter file"
        dialogs.confirm_answer = False                  # "not checked yet": nothing is saved
        dialogs.save_answer = target
        editor.save()
        assert not os.path.exists(target), "saved without confirming suggested headings"
        dialogs.confirm_answer = True
        editor.save()
        assert os.path.exists(target), "manifest not saved"
        assert not editor.alive(), "editor still open"
        assert win.manifest_var.get() == target, win.manifest_var.get()
        run_and_wait(root, win)
        assert win.status_var.get().startswith("Result: PASS"), win.status_var.get()
        os.remove(target)
        return "2 chapters ordered, headings suggested and confirmed, saved, PASS"
    finally:
        dialogs.confirm_answer = True
        win.close()


@item("Welcome screen, example button and book map")
def t_welcome_and_map(manifest, book, dialogs):
    root, win = new_window()
    try:
        assert "Welcome to Publishing Checker" in report_text(win), report_text(win)[:80]
        example = [b for b in win.welcome_buttons if str(b.cget("text")) == "Try the example"][0]
        example.invoke()                               # reads the program's example; changes nothing
        assert os.path.basename(win.manuscript_var.get()) == "assembled_with_problems.txt"
        run_and_wait(root, win)
        assert win.map_visible, "book map not shown"
        assert [e.status for e in win.map_entries] == ["attention"] * 3, [e.status for e in win.map_entries]
        root.update()
        x1, x2 = win.map_layout[2]
        middle = (x1 + x2) // 2
        win.book_map.event_generate("<Motion>", x=middle, y=8)
        root.update()
        assert "Chapter 3" in win.hint_var.get(), win.hint_var.get()
        win.report_box.see("1.0")
        win.book_map.event_generate("<Button-1>", x=middle, y=8)
        root.update()
        line = win.map_entries[2].line
        box = win.report_box
        assert box.bbox(f"{line}.0") is not None, "chapter 3 not scrolled into view"
        assert box.get(f"{line}.0", f"{line}.end").startswith("[D3] "), box.get(f"{line}.0", f"{line}.end")
        return f"3 chapter blocks; click jumped to line {line}"
    finally:
        win.close()


@item("EPUB manuscript and a Word file with a footnote")
def t_epub_and_footnote(manifest, book, dialogs):
    folder = os.path.dirname(manifest)
    epub_path = os.path.join(folder, "Le livre – été.epub")
    book_epub(epub_path, CHAPTERS)
    root, win = new_window()
    try:
        win.manifest_var.set(manifest)
        win.manuscript_var.set(epub_path)
        run_and_wait(root, win)
        assert report_text(win).rstrip().endswith("RESULT: PASS"), report_text(win)[-200:]
        assert win.map_visible and [e.status for e in win.map_entries] == ["ok"] * len(CHAPTERS), \
            [e.status for e in win.map_entries]
        # The same book as Word, with a changed footnote: the comparison card shows the note text.
        notes_manifest = os.path.join(folder, "notes.json")
        source = os.path.join(folder, "note source.docx")
        heading, body = CHAPTERS[0]
        ref = f'<w:p><w:r><w:t>{body[0]}</w:t></w:r>{note_ref(1)}</w:p>'
        make_docx_with_notes(source, [heading, ref] + body[1:], footnotes={1: ["Harbour records, 1890."]})
        write(notes_manifest, '{"manifest_version": 1, "sources_include_heading": true, "chapters": '
              '[{"heading": "%s", "source": "note source.docx"}]}' % heading)
        changed = os.path.join(folder, "note book.docx")
        make_docx_with_notes(changed, [heading, ref.replace('w:id="1"', 'w:id="4"')] + body[1:],
                             footnotes={4: ["Harbour records, 1891."]})
        win.manifest_var.set(notes_manifest)
        win.manuscript_var.set(changed)
        run_and_wait(root, win)
        text = report_text(win)
        assert text.rstrip().endswith("RESULT: DIFFERENCES"), text[-200:]
        assert "\\u200B" not in text and "\u200b" not in text, "invisible note mark shown"
        items = [i for g in win.nav.get_children("") for i in win.nav.get_children(g)]
        target = [i for i in items if "D1" in win.nav.item(i, "text")][0]
        win.nav.selection_set(target)
        root.update()
        assert win.compare_visible, "comparison card not shown"
        shown = [win.compare_texts[k].get("1.0", "end-1c") for k in ("expected", "actual")]
        assert "[footnote text] Harbour records, 1890." in shown[0], shown
        assert "[footnote text] Harbour records, 1891." in shown[1], shown
        card = win.compare_texts["actual"]
        ranges = card.tag_ranges("changed")
        assert [card.get(a, b) for a, b in zip(ranges[0::2], ranges[1::2])] == ["1891"], "highlight"
        return "EPUB passed; footnote change shown as [footnote text] in the card"
    finally:
        win.close()


@item("OpenDocument manuscript, and an e-book page left out in the editor")
def t_odt_and_skip(manifest, book, dialogs):
    folder = os.path.dirname(manifest)
    odt_path = os.path.join(folder, "Le livre – été.odt")
    book_odt(odt_path, CHAPTERS)
    epub_path = os.path.join(folder, "Le livre avec page de titre.epub")
    book_epub(epub_path, CHAPTERS, front=["Le livre", "Copyright 2026."])
    target = os.path.join(folder, "manifest – e-book.json")
    root, win = new_window()
    try:
        win.manifest_var.set(manifest)
        win.manuscript_var.set(odt_path)
        run_and_wait(root, win)
        assert report_text(win).rstrip().endswith("RESULT: PASS"), report_text(win)[-200:]
        win.manuscript_var.set(epub_path)
        run_and_wait(root, win)
        assert report_text(win).rstrip().endswith("RESULT: DIFFERENCES"), report_text(win)[-200:]
        win.open_manifest_editor(True)
        editor = win.editor
        editor.skip_var.set("front.xhtml")
        root.update()
        assert editor.draft.epub_skip == ["front.xhtml"], editor.draft.epub_skip
        dialogs.save_answer = target
        editor.save()
        assert os.path.exists(target), "manifest not saved"
        assert win.manifest_var.get() == target, win.manifest_var.get()
        run_and_wait(root, win)
        text = report_text(win)
        assert text.rstrip().endswith("RESULT: PASS (LIMITED COVERAGE)"), text[-200:]
        assert "front.xhtml" in text, "left-out page not named"
        os.remove(target)
        return ".odt PASS; title page left out in the editor gave PASS (LIMITED COVERAGE)"
    finally:
        win.close()


def main():
    print(f"Publishing Checker {__version__} - real window self-test")
    print(f"System: {platform.system()} {platform.release()} ({platform.version()}), "
          f"Python {platform.python_version()}, Tk {tk.TkVersion}")
    base = tempfile.mkdtemp(prefix="pc-gui-")
    folder = os.path.join(base, "Mes livres – été 2026", "copie de l'exemple")
    os.makedirs(folder)
    print(f"Test folder (spaces and non-ASCII characters): {folder}")
    dialogs = Dialogs()
    dialogs.install()
    try:
        manifest, book = build(folder)
        for test in (t_window, t_invalid_then_valid, t_responsive, t_copy, t_save,
                     t_changed_after, t_changed_during, t_paths_changed, t_close,
                     t_marks_and_navigator, t_find_copy_zoom, t_manifest_editor,
                     t_welcome_and_map, t_epub_and_footnote, t_odt_and_skip):
            test(manifest, book, dialogs)
    finally:
        dialogs.restore()
        shutil.rmtree(base, ignore_errors=True)
    for status, name, detail in RESULTS:
        print(f"{status}  {name}" + (f"  ({detail.splitlines()[0]})" if detail else ""))
        if status == "FAIL":
            print("      " + "\n      ".join(detail.splitlines()[1:]))
    failed = sum(1 for r in RESULTS if r[0] == "FAIL")
    print(f"{len(RESULTS) - failed} passed, {failed} failed.  "
          "Not covered: visual appearance and the native file dialogs (answers were supplied by the script).")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
