"""The manifest editor window: choose the approved chapter files, put them in
order, type (or confirm suggested) headings, and save manifest.json.

The logic lives in manifest_builder.py. Saving goes through saving.save_report
with the same protections as a report: never over a chapter file, the front
matter or the manuscript, and replacing an existing manifest only after an
explicit yes.
"""

from __future__ import annotations

import os
import re

from . import manifest_builder as mb
from .manifest import load_manifest
from .presentation import safe_text
from .saving import ReportSaveError, save_report, target_snapshot

COLUMNS = (("number", "#", 40), ("heading", "Heading (exactly as in the manuscript)", 320),
           ("file", "Chapter file", 220), ("protected", "Protected", 80), ("origin", "Heading from", 190))


def _natural(path: str):
    """Sort key so that chapter2 comes before chapter10."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", os.path.basename(path))]


class ManifestEditor:
    def __init__(self, app, manifest_path: str = "", manuscript_path: str = ""):
        self.app, self.tk, self.ttk = app, app.tk, app.ttk
        self.manifest_path = manifest_path
        self.manuscript = manuscript_path
        self.dirty = False
        self.win = None
        if manifest_path:
            draft, reasons = mb.load_draft(manifest_path)
            if draft is None:
                app.messagebox.showerror("Edit manifest", "This manifest cannot be opened for editing:\n\n"
                                         + "\n".join(safe_text(r) for r in reasons[:5])
                                         + "\n\nFix it in Notepad, or click New... to make a new one.")
                return
        else:
            draft = mb.Draft()
        self.draft = draft
        self._build()
        self.refresh()

    # ------------------------------------------------------------ layout
    def _build(self) -> None:
        tk, ttk, app = self.tk, self.ttk, self.app
        s = app.scale
        win = self.win = tk.Toplevel(app.root)
        name = os.path.basename(self.manifest_path)
        win.title(f"Edit manifest - {safe_text(name)}" if name else "New manifest")
        win.geometry(f"{int(980 * s)}x{int(700 * s)}")
        win.minsize(int(760 * s), int(520 * s))
        win.transient(app.root)
        win.protocol("WM_DELETE_WINDOW", self.cancel)
        frame = ttk.Frame(win, padding=int(12 * s))
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)

        top = ttk.Frame(frame)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="Book title (optional):").grid(row=0, column=0, sticky="w")
        self.title_var = tk.StringVar(value=self.draft.title)
        ttk.Entry(top, textvariable=self.title_var).grid(row=0, column=1, sticky="ew", padx=6)
        self.title_var.trace_add("write", lambda *_a: self.changed(title=True))

        mode = ttk.LabelFrame(frame, text="The chapter files", padding=int(8 * s))
        mode.grid(row=1, column=0, sticky="ew", pady=(10, 6))
        self.include_var = tk.BooleanVar(value=self.draft.sources_include_heading)
        ttk.Radiobutton(mode, variable=self.include_var, value=False,
                        text="contain only the chapter text (I type each heading below)",
                        command=self.mode_changed).pack(anchor="w")
        ttk.Radiobutton(mode, variable=self.include_var, value=True,
                        text="start with the chapter heading as their first paragraph",
                        command=self.mode_changed).pack(anchor="w")

        table = ttk.Frame(frame)
        table.grid(row=2, column=0, sticky="nsew")
        frame.rowconfigure(2, weight=1)
        self.table = ttk.Treeview(table, columns=[c[0] for c in COLUMNS], show="headings",
                                  selectmode="browse", height=10)
        for key, title, width in COLUMNS:
            self.table.heading(key, text=title)
            self.table.column(key, width=int(width * s), stretch=key in ("heading", "file"),
                              anchor="center" if key in ("number", "protected") else "w")
        self.table.tag_configure("suggested", foreground="#8a6100")
        self.table.tag_configure("missing", foreground="#b00020")
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.table.bind("<<TreeviewSelect>>", lambda _e: self.selected())

        actions = ttk.Frame(frame)
        actions.grid(row=3, column=0, sticky="ew", pady=6)
        for text, command in (("Add chapter files...", self.add_files), ("Remove", self.remove),
                              ("Move up", lambda: self.move(-1)), ("Move down", lambda: self.move(1)),
                              ("Suggest headings", self.suggest)):
            ttk.Button(actions, text=text, command=command).pack(side="left", padx=(0, 6))

        edit = ttk.LabelFrame(frame, text="Selected chapter", padding=int(8 * s))
        edit.grid(row=4, column=0, sticky="ew")
        edit.columnconfigure(1, weight=1)
        ttk.Label(edit, text="Heading:").grid(row=0, column=0, sticky="w")
        self.heading_var = tk.StringVar()
        self.heading_entry = ttk.Entry(edit, textvariable=self.heading_var, state="disabled")
        self.heading_entry.grid(row=0, column=1, sticky="ew", padx=6)
        self.protected_var = tk.BooleanVar()
        self.protected_check = ttk.Checkbutton(edit, text="Protected (any change in it is flagged as protected)",
                                               variable=self.protected_var, command=self.protected_changed,
                                               state="disabled")
        self.protected_check.grid(row=0, column=2, sticky="w")
        self.heading_var.trace_add("write", lambda *_a: self.heading_changed())
        self.file_var = tk.StringVar()
        ttk.Label(edit, textvariable=self.file_var, foreground="#5f6368").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(4, 0))

        front = ttk.Frame(frame)
        front.grid(row=5, column=0, sticky="ew", pady=(8, 0))
        front.columnconfigure(1, weight=1)
        ttk.Label(front, text="Front matter (optional):").grid(row=0, column=0, sticky="w")
        self.front_var = tk.StringVar()
        ttk.Entry(front, textvariable=self.front_var, state="readonly").grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(front, text="Browse...", command=self.pick_front).grid(row=0, column=2)
        ttk.Button(front, text="Clear", command=self.clear_front).grid(row=0, column=3, padx=(6, 0))
        ttk.Label(front, text="E-book pages to leave out (optional):").grid(row=1, column=0, sticky="w",
                                                                           pady=(6, 0))
        self.skip_var = tk.StringVar(value=", ".join(self.draft.epub_skip))
        ttk.Entry(front, textvariable=self.skip_var).grid(row=1, column=1, columnspan=3, sticky="ew",
                                                          padx=(6, 0), pady=(6, 0))
        self.skip_var.trace_add("write", lambda *_a: self.skip_changed())
        ttk.Label(front, text="For an EPUB manuscript only: file names such as cover.xhtml, copyright.xhtml, "
                  "separated by commas. They are named in the report and not compared.",
                  foreground="#5f6368").grid(row=2, column=1, columnspan=3, sticky="w", padx=(6, 0))

        self.problem_label = tk.Label(frame, anchor="w", justify="left", font=(app.ui_font, 10))
        self.problem_label.grid(row=6, column=0, sticky="ew", pady=(10, 0))
        frame.bind("<Configure>", lambda e: self.problem_label.configure(wraplength=max(300, e.width - 30)))

        bottom = ttk.Frame(frame)
        bottom.grid(row=7, column=0, sticky="ew", pady=(10, 0))
        ttk.Button(bottom, text="Cancel", command=self.cancel).pack(side="right")
        self.save_button = ttk.Button(bottom, text="Save manifest...", style="Accent.TButton", command=self.save)
        self.save_button.pack(side="right", padx=(0, 8))
        ttk.Label(bottom, text="Headings must match the manuscript exactly, including quotes and dashes.",
                  foreground="#5f6368").pack(side="left")
        win.bind("<Escape>", lambda _e: self.cancel())

    # ------------------------------------------------------------ state
    def alive(self) -> bool:
        try:
            return self.win is not None and bool(self.win.winfo_exists())
        except self.tk.TclError:
            return False

    def focus(self) -> None:
        self.win.lift()
        self.win.focus_set()

    def index(self) -> int | None:
        selection = self.table.selection()
        return int(selection[0]) if selection else None

    def changed(self, title: bool = False) -> None:
        self.dirty = True
        if title:
            self.draft.title = self.title_var.get()
        self.refresh_problems()

    def refresh(self, select: int | None = None) -> None:
        table = self.table
        table.delete(*table.get_children(""))
        for n, chapter in enumerate(self.draft.chapters):
            missing = not os.path.isfile(chapter.source)
            tags = ("missing",) if missing else ("suggested",) if chapter.origin != mb.TYPED else ()
            table.insert("", "end", iid=str(n), tags=tags, values=(
                n + 1, safe_text(chapter.heading) or "(type the heading)",
                safe_text(os.path.basename(chapter.source)) + ("  (missing)" if missing else ""),
                "yes" if chapter.protected else "", chapter.origin if chapter.heading else ""))
        self.front_var.set(safe_text(self.draft.front_matter))
        if select is not None and 0 <= select < len(self.draft.chapters):
            table.selection_set(str(select))
            table.see(str(select))
        else:
            self.selected()
        self.refresh_problems()

    def refresh_problems(self) -> None:
        issues = mb.problems(self.draft, self.manifest_path or None)
        suggested = sum(1 for c in self.draft.chapters if c.heading and c.origin != mb.TYPED)
        if issues:
            text = "To fix before saving:\n" + "\n".join("  • " + safe_text(i) for i in issues[:6])
            if len(issues) > 6:
                text += f"\n  • ... and {len(issues) - 6} more"
            color = "#b00020"
        elif suggested:
            text = (f"⚠ {suggested} heading(s) were filled in automatically (shown in amber). Compare "
                    "each with your approved list; click a chapter to correct its heading.")
            color = "#8a6100"
        else:
            text = f"✓ Ready to save: {len(self.draft.chapters)} chapter(s)."
            color = "#1b6e20"
        self.problem_label.configure(text=text, fg=color)

    # ----------------------------------------------------------- actions
    def selected(self) -> None:
        i = self.index()
        state = "normal" if i is not None else "disabled"
        self.heading_entry.configure(state=state)
        self.protected_check.configure(state=state)
        self._loading = True
        if i is None:
            self.heading_var.set("")
            self.protected_var.set(False)
            self.file_var.set("Select a chapter to edit its heading.")
        else:
            chapter = self.draft.chapters[i]
            self.heading_var.set(chapter.heading)
            self.protected_var.set(chapter.protected)
            self.file_var.set("File: " + safe_text(chapter.source)
                              + (f"   (heading {chapter.origin})" if chapter.origin != mb.TYPED else ""))
        self._loading = False

    def heading_changed(self) -> None:
        i = self.index()
        if getattr(self, "_loading", False) or i is None:
            return
        chapter = self.draft.chapters[i]
        if self.heading_var.get() != chapter.heading:
            chapter.heading, chapter.origin = self.heading_var.get(), mb.TYPED
            self.table.set(str(i), "heading", safe_text(chapter.heading) or "(type the heading)")
            self.table.set(str(i), "origin", mb.TYPED if chapter.heading else "")
            self.table.item(str(i), tags=())
            self.changed()

    def protected_changed(self) -> None:
        i = self.index()
        if i is None:
            return
        self.draft.chapters[i].protected = bool(self.protected_var.get())
        self.table.set(str(i), "protected", "yes" if self.draft.chapters[i].protected else "")
        self.changed()

    def mode_changed(self) -> None:
        self.draft.sources_include_heading = bool(self.include_var.get())
        for chapter in self.draft.chapters:     # suggestions depended on the old setting
            if chapter.origin != mb.TYPED:
                chapter.heading, chapter.origin = "", mb.TYPED
        self.apply_suggestions(quiet=True)
        self.dirty = True
        self.refresh(self.index())

    def add_files(self) -> None:
        paths = self.app.filedialog.askopenfilenames(
            parent=self.win, title="Choose the approved chapter files",
            filetypes=[("Word, OpenDocument or text", "*.docx *.odt *.txt"), ("All files", "*.*")])
        if isinstance(paths, str):
            paths = self.app.root.tk.splitlist(paths)
        known = {os.path.normcase(os.path.abspath(c.source)) for c in self.draft.chapters}
        new = sorted((os.path.abspath(p) for p in paths if os.path.normcase(os.path.abspath(p)) not in known),
                     key=_natural)
        if not new:
            return
        self.draft.chapters += [mb.ChapterDraft(p) for p in new]
        self.apply_suggestions(quiet=True)
        self.dirty = True
        self.refresh(len(self.draft.chapters) - len(new))

    def remove(self) -> None:
        i = self.index()
        if i is None:
            return
        del self.draft.chapters[i]
        self.dirty = True
        self.refresh(min(i, len(self.draft.chapters) - 1))

    def move(self, step: int) -> None:
        i = self.index()
        if i is None or not 0 <= i + step < len(self.draft.chapters):
            return
        chapters = self.draft.chapters
        chapters[i], chapters[i + step] = chapters[i + step], chapters[i]
        self.dirty = True
        self.refresh(i + step)

    def apply_suggestions(self, quiet: bool = False) -> int:
        try:
            self.win.config(cursor="watch")
            self.win.update_idletasks()
            found = mb.suggest_headings(self.draft, self.manuscript)
        finally:
            self.win.config(cursor="")
        for i, (heading, origin) in found.items():
            self.draft.chapters[i].heading, self.draft.chapters[i].origin = heading, origin
        if not quiet and not found:
            missing = sum(1 for c in self.draft.chapters if not c.heading.strip())
            if missing:
                how = ("Choose the assembled manuscript in the main window first: headings are suggested "
                       "from the paragraph just before each chapter's first paragraph."
                       if not self.draft.sources_include_heading else
                       "The first paragraph of those chapter files could not be read.")
                self.app.messagebox.showinfo("Suggest headings", f"No suggestions for {missing} chapter(s). {how}",
                                             parent=self.win)
        return len(found)

    def suggest(self) -> None:
        if self.apply_suggestions():
            self.dirty = True
        self.refresh(self.index())

    def pick_front(self) -> None:
        path = self.app.filedialog.askopenfilename(
            parent=self.win, title="Choose the approved front matter file",
            filetypes=[("Word, OpenDocument or text", "*.docx *.odt *.txt"), ("All files", "*.*")])
        if path:
            self.draft.front_matter = os.path.abspath(path)
            self.dirty = True
            self.refresh(self.index())

    def skip_changed(self) -> None:
        names = mb.parse_epub_skip(self.skip_var.get())
        if names != self.draft.epub_skip:
            self.draft.epub_skip = names
            self.changed()

    def clear_front(self) -> None:
        if self.draft.front_matter:
            self.draft.front_matter = ""
            self.dirty = True
            self.refresh(self.index())

    def _initial_folder(self) -> str:
        if self.manifest_path:
            return os.path.dirname(os.path.abspath(self.manifest_path))
        folders = [os.path.dirname(c.source) for c in self.draft.chapters]
        if not folders:
            return ""
        try:
            common = os.path.commonpath(folders)
        except ValueError:
            return folders[0]
        if os.path.basename(common).lower() in ("sources", "chapters", "approved", "source"):
            return os.path.dirname(common)
        return common

    def save(self) -> None:
        app = self.app
        issues = mb.problems(self.draft, None)
        if issues:
            app.messagebox.showerror("Manifest not saved", "To fix first:\n\n"
                                     + "\n".join(safe_text(i) for i in issues[:6]), parent=self.win)
            return
        path = app.filedialog.asksaveasfilename(
            parent=self.win, title="Save manifest as", defaultextension=".json",
            initialdir=self._initial_folder(),
            initialfile=os.path.basename(self.manifest_path) or "manifest.json",
            filetypes=[("Manifest (JSON)", "*.json")])
        if not path:
            return
        unconfirmed = [n for n, c in enumerate(self.draft.chapters, start=1) if c.origin == mb.FROM_MANUSCRIPT]
        if unconfirmed and not app.messagebox.askyesno(
                "Check the suggested headings",
                f"{len(unconfirmed)} heading(s) were copied from the manuscript (chapters "
                + ", ".join(map(str, unconfirmed[:12])) + (", ..." if len(unconfirmed) > 12 else "")
                + "). A manifest says what is approved, so a mistake in the manuscript's heading would "
                "be accepted as correct.\n\nHave you compared them with your approved list?", parent=self.win):
            return
        try:
            text = mb.to_json(self.draft, path)
        except ValueError as exc:
            app.messagebox.showerror("Manifest not saved", safe_text(str(exc)), parent=self.win)
            return
        protected = self.draft.input_paths() + ([self.manuscript] if self.manuscript else [])
        try:
            observed = target_snapshot(path)
            if observed is not None and not app.messagebox.askyesno(
                    "Replace existing manifest?", "Replace the existing file at:\n" + safe_text(path)
                    + "\n\nThis cannot be undone.", parent=self.win):
                return
            written = save_report(text, path, protected, overwrite=observed is not None,
                                  expected_target=observed, extension=".json")
        except ReportSaveError as exc:
            message = re.sub(r"\breport\b", "manifest", str(exc))
            app.messagebox.showerror("Manifest not saved", safe_text(message), parent=self.win)
            return
        manifest, findings = load_manifest(written)
        if manifest is None:      # cannot happen for a draft without problems; never hide it
            app.messagebox.showerror("Manifest saved, but not valid", "\n".join(
                safe_text(f.message) for f in findings[:5]), parent=self.win)
            return
        self.dirty = False
        self.win.destroy()
        app.manifest_saved(written)
        app.messagebox.showinfo("Manifest saved", f"Manifest saved to:\n{safe_text(written)}\n\n"
                                "Choose the assembled manuscript (if you have not yet) and click Run check.")

    def cancel(self) -> None:
        if self.dirty and not self.app.messagebox.askyesno(
                "Discard changes?", "Close without saving this manifest?", parent=self.win):
            return
        self.win.destroy()
