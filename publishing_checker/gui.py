"""Simple Tkinter window: pick files, run the check, read and save the report.

Nothing is written to disk unless the user clicks "Save report..." and picks
a file name. Tkinter is imported only when the window is opened, so the
command-line tool works without it.
"""

from __future__ import annotations

import os
import queue
import sys
import threading

from .check import DIFFERENCES, INCOMPLETE, PASS, run_check
from .report import render
from .saving import ReportSaveError, save_report

STATUS_COLORS = {PASS: "#1b6e20", DIFFERENCES: "#a35200", INCOMPLETE: "#b00020"}
STATUS_TEXT = {PASS: "PASS", DIFFERENCES: "DIFFERENCES FOUND", INCOMPLETE: "ERROR - CHECK INCOMPLETE"}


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

    root.title("Publishing Checker")
    root.geometry("900x650")
    root.minsize(600, 400)
    state = {"result": None, "text": "", "busy": False}
    finished: queue.Queue = queue.Queue()   # worker thread -> window: (inputs, result, text, error)

    manifest_var = tk.StringVar()
    manuscript_var = tk.StringVar()
    status_var = tk.StringVar(value="Choose the manifest and the assembled manuscript, then click Run check.")

    frame = tk.Frame(root, padx=10, pady=10)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)

    def pick_manifest() -> None:
        path = filedialog.askopenfilename(title="Choose the manifest",
                                          filetypes=[("Manifest (JSON)", "*.json"), ("All files", "*.*")])
        if path:
            manifest_var.set(path)

    def pick_manuscript() -> None:
        path = filedialog.askopenfilename(title="Choose the assembled manuscript",
                                          filetypes=[("Word or text", "*.docx *.txt"), ("All files", "*.*")])
        if path:
            manuscript_var.set(path)

    tk.Label(frame, text="Manifest (.json):").grid(row=0, column=0, sticky="w")
    tk.Entry(frame, textvariable=manifest_var).grid(row=0, column=1, sticky="ew", padx=5)
    tk.Button(frame, text="Browse...", command=pick_manifest).grid(row=0, column=2)
    tk.Label(frame, text="Assembled manuscript:").grid(row=1, column=0, sticky="w", pady=(5, 0))
    tk.Entry(frame, textvariable=manuscript_var).grid(row=1, column=1, sticky="ew", padx=5, pady=(5, 0))
    tk.Button(frame, text="Browse...", command=pick_manuscript).grid(row=1, column=2, pady=(5, 0))

    buttons = tk.Frame(frame)
    buttons.grid(row=2, column=0, columnspan=3, sticky="w", pady=10)
    run_button = tk.Button(buttons, text="Run check", width=14)
    run_button.pack(side="left")
    save_button = tk.Button(buttons, text="Save report...", width=14, state="disabled")
    save_button.pack(side="left", padx=10)

    status_label = tk.Label(frame, textvariable=status_var, anchor="w", font=("TkDefaultFont", 11, "bold"))
    status_label.grid(row=3, column=0, columnspan=3, sticky="ew")

    report_box = ScrolledText(frame, wrap="word", font=("Consolas", 10) if os.name == "nt" else ("Courier", 10))
    report_box.grid(row=4, column=0, columnspan=3, sticky="nsew", pady=(5, 0))
    frame.rowconfigure(4, weight=1)
    report_box.configure(state="disabled")
    # A disabled Text widget does not take keyboard focus on click, so Ctrl+C
    # would not copy a selection; giving it focus keeps it read-only but copyable.
    report_box.bind("<Button-1>", lambda _e: report_box.focus_set())

    def show(text: str) -> None:
        report_box.configure(state="normal")
        report_box.delete("1.0", "end")
        report_box.insert("1.0", text)
        report_box.configure(state="disabled")
    # A disabled Text widget does not take keyboard focus on click, so Ctrl+C
    # would not copy a selection; giving it focus keeps it read-only but copyable.
    report_box.bind("<Button-1>", lambda _e: report_box.focus_set())

    def inputs_changed(*_args) -> None:
        # A shown report belongs to the files that were checked; don't save it
        # under the impression it describes newly selected files.
        if state["result"] is not None:
            state["result"] = None
            save_button.configure(state="disabled")
            status_var.set("Files changed - click Run check again.")
            status_label.configure(fg="black")

    manifest_var.trace_add("write", inputs_changed)
    manuscript_var.trace_add("write", inputs_changed)

    def current_inputs() -> tuple[str, str]:
        return manifest_var.get().strip(), manuscript_var.get().strip()

    def run() -> None:
        if state["busy"]:
            return
        inputs = current_inputs()
        if not all(inputs):
            messagebox.showwarning("Publishing Checker", "Please choose both files first.")
            return
        # The check runs on a worker thread so the window stays responsive on
        # large or heavily changed books. The worker never touches Tk; it hands
        # its result to the window through a queue polled with root.after().
        state["busy"], state["result"] = True, None
        save_button.configure(state="disabled")
        run_button.configure(state="disabled")
        status_var.set("Checking... (a long or heavily changed book can take a minute)")
        status_label.configure(fg="black")
        show("Checking...")
        root.config(cursor="watch")

        def work() -> None:
            try:
                result = run_check(*inputs)
                finished.put((inputs, result, render(result), None))
            except Exception as exc:  # reported in the window, never as a pass
                finished.put((inputs, None, "", exc))

        threading.Thread(target=work, name="publishing-check", daemon=True).start()
        root.after(100, collect)

    def collect() -> None:
        try:
            inputs, result, text, error = finished.get_nowait()
        except queue.Empty:
            root.after(100, collect)
            return
        state["busy"] = False
        run_button.configure(state="normal")
        root.config(cursor="")
        if error is not None:  # never show a stale or partial report as a result
            show(f"ERROR - the check stopped unexpectedly: {error!r}\nThis is NOT a pass.")
            status_var.set("ERROR - CHECK INCOMPLETE")
            status_label.configure(fg=STATUS_COLORS[INCOMPLETE])
            return
        show(text)
        if current_inputs() != inputs:
            # The files were changed while the check ran: this report describes
            # the previous selection, so it must not be saved as if it were current.
            status_var.set("Files changed while checking - click Run check again.")
            status_label.configure(fg="black")
            return
        state["result"], state["text"] = result, text
        status_var.set(f"Result: {STATUS_TEXT[result.status]}")
        status_label.configure(fg=STATUS_COLORS[result.status])
        save_button.configure(state="normal")

    def save() -> None:
        result = state["result"]
        if result is None:
            return
        stem = os.path.splitext(os.path.basename(result.manuscript_path))[0]
        path = filedialog.asksaveasfilename(title="Save report as", defaultextension=".txt",
                                            initialdir=os.path.dirname(result.manuscript_path),
                                            initialfile=f"{stem} - check report.txt",
                                            filetypes=[("Text file", "*.txt")])
        if not path:
            return
        # The save dialog has already asked the user to confirm replacing an
        # existing file; input files are still refused by save_report.
        try:
            written = save_report(state["text"], path, result.protected_paths(),
                                  overwrite=os.path.exists(path), inputs_known=result.inputs_known)
        except ReportSaveError as exc:
            messagebox.showerror("Report not saved", str(exc))
            return
        messagebox.showinfo("Report saved", f"Report saved to:\n{written}")

    run_button.configure(command=run)
    save_button.configure(command=save)
    root.mainloop()
    return 0
