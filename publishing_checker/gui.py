"""Simple Tkinter window: pick files, run the check, read and save the report.

Nothing is written to disk unless the user clicks "Save report..." and picks
a file name. Tkinter is imported only when the window is opened, so the
command-line tool works without it.

Threading: the check runs on a worker thread so the window stays responsive.
The worker never touches Tk; it puts its result on a queue that the window
polls with root.after(). Only the Tk thread updates widgets.
"""

from __future__ import annotations

import os
import queue
import sys
import threading

from . import __version__
from .check import DIFFERENCES, INCOMPLETE, PASS, PASS_LIMITED, changed_inputs, run_check
from .report import render
from .saving import ReportSaveError, save_report, target_snapshot
from .presentation import safe_text, report_filename

STATUS_COLORS = {PASS: "#1b6e20", PASS_LIMITED: "#7a5a00", DIFFERENCES: "#a35200", INCOMPLETE: "#b00020"}
STATUS_TEXT = {
    PASS: "PASS - supported text matches (see the report for what was compared)",
    PASS_LIMITED: "PASS (LIMITED COVERAGE) - text matches, but some content was not checked",
    DIFFERENCES: "DIFFERENCES FOUND",
    INCOMPLETE: "ERROR - CHECK INCOMPLETE",
}
STALE = "Input files changed after this check - run the check again before relying on or saving it."


def _stat(path: str):
    try:
        st = os.stat(path)
        return st.st_size, st.st_mtime_ns
    except OSError:
        return None


class CheckerWindow:
    POLL_MS = 100       # how often the window looks for a finished check
    WATCH_MS = 2000     # how often the window looks for changed input files

    def __init__(self, root, tk, filedialog, messagebox, ScrolledText):
        self.root, self.tk = root, tk
        self.filedialog, self.messagebox = filedialog, messagebox
        self.result = None          # the result that may be saved (None = nothing current)
        self.text = ""
        self.busy = False
        self.closing = False
        self.finished: queue.Queue = queue.Queue()   # worker -> window: (inputs, result, text, error)
        self.snapshot: dict[str, object] = {}
        self.timers: set = set()      # pending root.after() ids, cancelled on close

        root.title(f"Publishing Checker {__version__}")
        root.geometry("900x650")
        root.minsize(600, 400)
        root.protocol("WM_DELETE_WINDOW", self.close)

        self.manifest_var = tk.StringVar()
        self.manuscript_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Choose the manifest and the assembled manuscript, then click Run check.")
        self.manifest_display = tk.StringVar()
        self.manuscript_display = tk.StringVar()

        frame = tk.Frame(root, padx=10, pady=10)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        tk.Label(frame, text="Manifest (.json):").grid(row=0, column=0, sticky="w")
        tk.Entry(frame, textvariable=self.manifest_display, state="readonly").grid(row=0, column=1, sticky="ew", padx=5)
        tk.Button(frame, text="Browse...", command=self.pick_manifest).grid(row=0, column=2)
        tk.Label(frame, text="Assembled manuscript:").grid(row=1, column=0, sticky="w", pady=(5, 0))
        tk.Entry(frame, textvariable=self.manuscript_display, state="readonly").grid(row=1, column=1, sticky="ew", padx=5, pady=(5, 0))
        tk.Button(frame, text="Browse...", command=self.pick_manuscript).grid(row=1, column=2, pady=(5, 0))

        buttons = tk.Frame(frame)
        buttons.grid(row=2, column=0, columnspan=3, sticky="w", pady=10)
        self.run_button = tk.Button(buttons, text="Run check", width=14)
        self.run_button.pack(side="left")
        self.save_button = tk.Button(buttons, text="Save report...", width=14, state="disabled")
        self.save_button.pack(side="left", padx=10)

        self.status_label = tk.Label(frame, textvariable=self.status_var, anchor="w", justify="left",
                                     font=("TkDefaultFont", 11, "bold"))
        self.status_label.grid(row=3, column=0, columnspan=3, sticky="ew")

        self.report_box = ScrolledText(frame, wrap="word",
                                       font=("Consolas", 10) if os.name == "nt" else ("Courier", 10))
        self.report_box.grid(row=4, column=0, columnspan=3, sticky="nsew", pady=(5, 0))
        frame.rowconfigure(4, weight=1)
        self.report_box.configure(state="disabled")
        # A disabled Text widget does not take keyboard focus on click, so Ctrl+C
        # would not copy a selection; giving it focus keeps it read-only but copyable.
        self.report_box.bind("<Button-1>", lambda _e: self.report_box.focus_set())

        self.manifest_var.trace_add("write", self.paths_changed)
        self.manuscript_var.trace_add("write", self.paths_changed)
        self.run_button.configure(command=self.run)
        self.save_button.configure(command=self.save)

    # ----------------------------------------------------------- helpers
    def pick_manifest(self) -> None:
        path = self.filedialog.askopenfilename(title="Choose the manifest",
                                               filetypes=[("Manifest (JSON)", "*.json"), ("All files", "*.*")])
        if path:
            self.manifest_var.set(path)

    def pick_manuscript(self) -> None:
        path = self.filedialog.askopenfilename(title="Choose the assembled manuscript",
                                               filetypes=[("Word or text", "*.docx *.txt"), ("All files", "*.*")])
        if path:
            self.manuscript_var.set(path)

    def show(self, text: str) -> None:
        self.report_box.configure(state="normal")
        self.report_box.delete("1.0", "end")
        self.report_box.insert("1.0", text)
        self.report_box.configure(state="disabled")

    def set_status(self, text: str, color: str = "black") -> None:
        self.status_var.set(text)
        self.status_label.configure(fg=color)

    def current_inputs(self) -> tuple[str, str]:
        return self.manifest_var.get(), self.manuscript_var.get()

    def later(self, ms: int, fn) -> None:
        if self.closing:
            return

        def fire() -> None:
            self.timers.discard(timer)
            if not self.closing:
                fn()
        fire.__name__ = fn.__name__
        try:
            timer = self.root.after(ms, fire)
            self.timers.add(timer)
        except self.tk.TclError:   # the window is already gone
            pass

    def mark_stale(self, message: str) -> None:
        """The shown report no longer describes the current files: forbid saving it."""
        self.result = None
        self.save_button.configure(state="disabled")
        self.set_status(message)

    # ------------------------------------------------------------ events
    def paths_changed(self, *_args) -> None:
        self.manifest_display.set(safe_text(self.manifest_var.get()))
        self.manuscript_display.set(safe_text(self.manuscript_var.get()))
        # A shown report belongs to the files that were checked; don't save it
        # under the impression it describes newly selected files.
        if self.result is not None:
            self.mark_stale("Files changed - click Run check again.")

    def run(self) -> None:
        if self.busy or self.closing:
            return
        inputs = self.current_inputs()
        if not all(inputs):
            self.messagebox.showwarning("Publishing Checker", "Please choose both files first.")
            return
        self.busy, self.result = True, None
        self.save_button.configure(state="disabled")
        self.run_button.configure(state="disabled")
        self.set_status("Checking... (a long or heavily changed book can take a minute)")
        self.show("Checking...")
        self.root.config(cursor="watch")

        def work() -> None:   # worker thread: no Tk calls here
            try:
                result = run_check(*inputs)
                self.finished.put((inputs, result, render(result), None))
            except Exception as exc:  # reported in the window, never as a pass
                self.finished.put((inputs, None, "", exc))

        threading.Thread(target=work, name="publishing-check", daemon=True).start()
        self.later(self.POLL_MS, self.collect)

    def collect(self) -> None:
        if self.closing:
            return
        try:
            inputs, result, text, error = self.finished.get_nowait()
        except queue.Empty:
            self.later(self.POLL_MS, self.collect)
            return
        self.busy = False
        self.run_button.configure(state="normal")
        self.root.config(cursor="")
        if error is not None:  # never show a stale or partial report as a result
            self.show(f"ERROR - the check stopped unexpectedly: {safe_text(repr(error))}\nThis is NOT a pass.")
            self.set_status(STATUS_TEXT[INCOMPLETE], "#b00020")
            return
        if self.current_inputs() != inputs:
            # The selection changed while the check ran: this report describes
            # the previous selection, so it must not be saved as if it were current.
            self.set_status("Files changed while checking - click Run check again.")
            self.show("The selection changed while checking. Run the check again.")
            return
        # The worker's final check predates delivery to the UI. Validate on both
        # sides of the watcher baseline so a change cannot become that baseline.
        if changed_inputs(result):
            self.mark_stale(STALE)
            self.show(text if result.status == INCOMPLETE else STALE)
            if result.status == INCOMPLETE:
                self.set_status(f"Result: {STATUS_TEXT[INCOMPLETE]}", STATUS_COLORS[INCOMPLETE])
            return
        self.snapshot = {rec.path: _stat(rec.path) for rec in result.inputs}
        if changed_inputs(result):
            self.show(STALE)
            self.mark_stale(STALE)
            return
        self.result, self.text = result, text
        self.show(text)
        self.set_status(f"Result: {STATUS_TEXT[result.status]}", STATUS_COLORS[result.status])
        self.save_button.configure(state="normal")
        self.later(self.WATCH_MS, self.watch)

    def watch(self) -> None:
        """Cheap periodic check (size and modification time) for edited inputs."""
        if self.closing or self.result is None:
            return
        if any(_stat(path) != seen for path, seen in self.snapshot.items()):
            self.mark_stale(STALE)
            return
        self.later(self.WATCH_MS, self.watch)

    def save(self) -> None:
        result = self.result
        if result is None:
            return

        def still_current() -> bool:   # exact check (SHA-256 of every input)
            changed = changed_inputs(result)
            if changed:
                self.mark_stale(STALE)
                self.messagebox.showerror("Report not saved",
                                          "These files changed after they were checked:\n"
                                          + "\n".join(safe_text(rec.display) for rec in changed)
                                          + "\n\nRun the check again, then save.")
            return not changed

        if not still_current():
            return
        stem = os.path.splitext(os.path.basename(result.manuscript_path))[0]
        path = self.filedialog.asksaveasfilename(title="Save report as", defaultextension=".txt",
                                                 initialdir=os.path.dirname(result.manuscript_path),
                                                 initialfile=report_filename(stem),
                                                 filetypes=[("Text file", "*.txt")])
        if not path:
            return
        try:
            observed = target_snapshot(path)
            if not still_current():
                return
            if observed is not None:
                if not self.messagebox.askyesno("Replace existing report?",
                        "Replace the existing file at:\n" + safe_text(path) + "\n\nThis cannot be undone."):
                    return
                if not still_current():
                    return
            written = save_report(self.text, path, result.protected_paths(),
                                  overwrite=observed is not None, inputs_known=result.inputs_known,
                                  expected_target=observed,
                                  expected_inputs=tuple((r.path, r.sha256) for r in result.inputs))
        except ReportSaveError as exc:
            self.messagebox.showerror("Report not saved", safe_text(str(exc)))
            return
        self.messagebox.showinfo("Report saved", f"Report saved to:\n{safe_text(written)}")

    def close(self) -> None:
        """Close at any time. A check still running is abandoned: it only reads
        files, and its result is discarded (the worker never touches the window)."""
        self.closing = True
        for timer in list(self.timers):   # no timer may fire after the window is gone
            try:
                self.root.after_cancel(timer)
            except self.tk.TclError:
                pass
        self.timers.clear()
        try:
            self.root.destroy()
        except self.tk.TclError:
            pass


def main() -> int:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox
        from tkinter.scrolledtext import ScrolledText
    except ImportError:
        print("The window needs Tkinter, which is not available in this Python installation.\n"
              "Use the command line instead: python -m publishing_checker MANIFEST MANUSCRIPT",
              file=sys.stderr)
        return 2
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"Could not open a window ({exc}). Use the command line instead.", file=sys.stderr)
        return 2
    CheckerWindow(root, tk, filedialog, messagebox, ScrolledText)
    root.mainloop()
    return 0
