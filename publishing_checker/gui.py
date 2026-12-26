"""The Publishing Checker window: pick files, run the check, read and save the report.

Nothing is written to disk unless the user clicks "Save report..." (or saves a
manifest in the manifest editor) and picks a file name. Tkinter is imported
only when the window is opened, so the command-line tool works without it.

Threading: the check runs on a worker thread so the window stays responsive.
The worker never touches Tk; it puts its result on a queue that the window
polls with root.after(). Only the Tk thread updates widgets.

What the window adds to the report (a coloured result banner, a navigator of
chapters and findings, colour marks, find) is display only: it is read from
the report text and the result, and never changes a result.
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import time

from . import __version__, report_view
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

# Banner colours: (background, text). Results use the status colours.
BANNER_STYLES = {
    PASS: ("#1b6e20", "#ffffff"), PASS_LIMITED: ("#8a6100", "#ffffff"),
    DIFFERENCES: ("#b45309", "#ffffff"), INCOMPLETE: ("#b00020", "#ffffff"),
    "idle": ("#e6ebf1", "#1f2937"), "busy": ("#d7e5f5", "#1f3a5f"), "stale": ("#5f6368", "#ffffff"),
}
# Colour marks in the report (see report_view.marks). Fonts are set separately.
REPORT_TAGS = {
    "title": {"foreground": "#1f3a5f"}, "section": {"foreground": "#1f3a5f"},
    "rule": {"foreground": "#a0a7b0"},
    "result-pass": {"foreground": "#1b6e20"}, "result-pass-limited": {"foreground": "#7a5a00"},
    "result-differences": {"foreground": "#a35200"}, "result-error": {"foreground": "#b00020"},
    "finding-error": {"foreground": "#b00020"}, "finding-difference": {"foreground": "#a35200"},
    "finding-note": {"foreground": "#3c5a80"},
    "count-error": {"foreground": "#b00020"}, "count-difference": {"foreground": "#a35200"},
    "overview-ok": {"foreground": "#1b6e20"}, "overview-attention": {"foreground": "#a35200"},
    "overview-incomplete": {"foreground": "#b00020"},
    "label-expected": {"foreground": "#1b6e20"}, "label-actual": {"foreground": "#a8321e"},
    "changed-expected": {"background": "#cfeeda", "foreground": "#0b4f1b"},
    "changed-actual": {"background": "#ffd8d2", "foreground": "#7d1a10"},
    "current": {"background": "#fff1b8"},
    "found": {"background": "#ffe58a"}, "found-current": {"background": "#ffb74d"},
}
BOLD_TAGS = {"title", "section", "result-pass", "result-pass-limited", "result-differences", "result-error",
             "finding-error", "finding-difference", "finding-note", "count-error", "count-difference",
             "label-expected", "label-actual", "changed-expected", "changed-actual"}
NAV_TAGS = {"ok": "#1b6e20", "attention": "#a35200", "incomplete": "#b00020",
            "error": "#b00020", "difference": "#a35200", "note": "#3c5a80", "group": "#1f3a5f"}
NAV_ICONS = {"ok": "✓", "attention": "✗", "incomplete": "⚠",
             "error": "⚠", "difference": "✗", "note": "•"}
MAP_COLORS = {"ok": "#3a9d5d", "attention": "#e07b00", "incomplete": "#c62828", "": "#9aa0a6"}
DEFAULT_HINT = "F5 run check  \u00b7  Ctrl+F find  \u00b7  Ctrl+S save"
WELCOME_TAGS = {
    "welcome-title": {"foreground": "#1f3a5f", "spacing1": 4, "spacing3": 10},
    "welcome-text": {"foreground": "#374151", "spacing3": 4},
    "welcome-step": {"foreground": "#111827", "spacing1": 6, "spacing3": 2},
    "welcome-number": {"foreground": "#2563a8"},
    "welcome-note": {"foreground": "#5f6368", "spacing1": 14},
}
MAX_MARKS = 20_000          # colour marks applied to one report (display only)
MAX_NAV_ROWS = 2_000        # navigator rows per group
FONT_SIZES = (8, 9, 10, 11, 12, 14, 16, 18, 20)
EXAMPLE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "example")
GUIDE = """How to check a book

1.  Manifest: the list of your approved chapter files, in order.
    Click "New manifest..." to make one without typing any code, or
    "Browse..." to choose an existing manifest.json.

2.  Assembled manuscript: the whole book as one .docx, .odt, .txt or .epub file
    (an EPUB is checked as the finished e-book readers get).

3.  Click "Run check" (or press F5). Your files are only read, never changed.

4.  Read the result at the top of the window:
      PASS                     the text matches the approved chapters
      PASS (LIMITED COVERAGE)  the text matches; some content (pictures,
                               headers, comments...) was not checked
      DIFFERENCES FOUND        click a difference on the left to see it
      CHECK INCOMPLETE         something could not be read: not a pass

5.  Click any chapter or finding on the left to jump to it in the report.
    In the report, [[ ]] marks exactly what differs: green is the approved
    text, red is what the manuscript has.

6.  "Save report..." keeps a copy as a .txt file. "Copy report" puts the
    whole report on the clipboard (to paste into an e-mail, for example).

7.  Word footnotes and endnotes are checked too: [footnote] shows where a
    note is, and [footnote text] its words. In an e-book (EPUB), the cover,
    copyright, contents and other pages count as text: include them in the
    approved text (the front matter file), or they are listed as added.

Keyboard: F5 run check, Ctrl+F find in the report, F3 next match,
Ctrl+S save report, Ctrl+plus / Ctrl+minus text size.

To find a reported paragraph in Word, press Ctrl+F in Word and search for
a few words from the excerpt. More help: README.md in the program folder."""


def _stat(path: str):
    try:
        st = os.stat(path)
        return st.st_size, st.st_mtime_ns
    except OSError:
        return None


def _enable_dpi_awareness() -> None:
    """Sharp text on scaled Windows displays (as IDLE does); a no-op elsewhere."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.OleDLL("shcore").SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class CheckerWindow:
    POLL_MS = 100       # how often the window looks for a finished check
    WATCH_MS = 2000     # how often the window looks for changed input files
    TICK_MS = 1000      # how often the elapsed time is updated during a check

    def __init__(self, root, tk, filedialog, messagebox, ScrolledText, ttk=None):
        if ttk is None:
            from tkinter import ttk
        self.root, self.tk, self.ttk = root, tk, ttk
        self._ScrolledText = ScrolledText
        self.filedialog, self.messagebox = filedialog, messagebox
        self.result = None          # the result that may be saved (None = nothing current)
        self.text = ""
        self.shown = ""             # the text in the report box (what "Copy report" copies)
        self.busy = False
        self.closing = False
        self.started = 0.0
        self.finished: queue.Queue = queue.Queue()   # worker -> window: (inputs, result, text, error)
        self.snapshot: dict[str, object] = {}
        self.timers: set = set()      # pending root.after() ids, cancelled on close
        self.nav_lines: dict = {}     # navigator row -> report line
        self.matches: list = []       # find: (start, end) indices
        self.match_index = -1
        self.editor = None
        self.scale = self._scale()
        self.font_size = 10

        root.title(f"Publishing Checker {__version__}")
        root.geometry(self._initial_size())
        root.minsize(int(720 * self.scale), int(480 * self.scale))
        root.protocol("WM_DELETE_WINDOW", self.close)

        # Order matters to the tests: manifest, manuscript, status come first.
        self.manifest_var = tk.StringVar()
        self.manuscript_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Choose the manifest and the assembled manuscript, then click Run check.")
        self.manifest_display = tk.StringVar()
        self.manuscript_display = tk.StringVar()
        self.banner_title_var = tk.StringVar()
        self.banner_detail_var = tk.StringVar()
        self.find_var = tk.StringVar()
        self.find_count_var = tk.StringVar()
        self.hint_var = tk.StringVar(value=DEFAULT_HINT)
        self.map_entries: list = []   # book map: chapter entries and their x ranges
        self.map_layout: list = []
        self.map_hover = None
        self.map_visible = False
        self.welcome_buttons: list = []

        self._style()
        self._icon()
        self._menu()
        self._files_panel()
        self._banner()
        self._results_panel()
        self._status_bar()
        self._keys()

        self.manifest_var.trace_add("write", self.paths_changed)
        self.manuscript_var.trace_add("write", self.paths_changed)
        self.find_var.trace_add("write", lambda *_a: self.find_all())
        self.run_button.configure(command=self.run)
        self.save_button.configure(command=self.save)
        self.set_banner("idle", "Ready to check",
                        "Choose the manifest and the assembled manuscript, then click Run check (F5). "
                        "New here? Help > Try the example.")
        self.show_welcome()

    # ------------------------------------------------------------ layout
    def _scale(self) -> float:
        try:
            return min(3.0, max(1.0, float(self.root.winfo_fpixels("1i")) / 96.0))
        except Exception:
            return 1.0

    def _initial_size(self) -> str:
        """About 1040 x 720 at 100% scaling, never larger than the screen
        (a 1366 x 768 laptop also has a title bar and a taskbar)."""
        width, height = int(1040 * self.scale), int(720 * self.scale)
        try:
            width = min(width, int(self.root.winfo_screenwidth()) - 40)
            height = min(height, int(self.root.winfo_screenheight()) - 110)
        except Exception:
            pass
        return f"{max(width, 720)}x{max(height, 480)}"

    def _style(self) -> None:
        try:
            style = self.ttk.Style(self.root)
            names = set(style.theme_names())
            if not names & {"vista", "aqua"} and "clam" in names:
                style.theme_use("clam")      # Windows and macOS keep their native look
            style.configure("Treeview", rowheight=int(22 * self.scale))
            style.configure("Accent.TButton", font=("TkDefaultFont", 10, "bold"))
        except Exception:
            pass
        mono = "Consolas" if os.name == "nt" else "Courier"
        try:
            families = set(self.root.tk.splitlist(self.root.tk.call("font", "families")))
            if os.name != "nt" and "DejaVu Sans Mono" in families:
                mono = "DejaVu Sans Mono"
        except Exception:
            pass
        self.mono = mono
        self.ui_font = "Segoe UI" if os.name == "nt" else "TkDefaultFont"

    def _icon(self) -> None:
        """The program icon, drawn at several sizes so Windows can pick a sharp
        one for the title bar and the taskbar (no image files needed)."""
        try:
            self.icons = [self._draw_icon(size) for size in (64, 48, 32, 16)]
            self.root.iconphoto(True, *self.icons)
        except Exception:
            self.icons = []
        self.icon = self.icons[0] if self.icons else None

    def _draw_icon(self, size: int):
        """A white page with a folded corner and a green check mark on a dark
        blue tile, drawn on a 32-unit grid scaled to `size` pixels."""
        img = self.tk.PhotoImage(width=size, height=size)
        u = size / 32.0

        def box(x1, y1, x2, y2, color):
            a, b = round(x1 * u), round(y1 * u)
            img.put(color, to=(a, b, max(round(x2 * u), a + 1), max(round(y2 * u), b + 1)))

        for x1, y1, x2, y2 in ((2, 0, 30, 32), (0, 2, 32, 30), (1, 1, 31, 31)):   # rounded tile
            box(x1, y1, x2, y2, "#1f3a5f")
        box(8, 5, 20, 27, "#ffffff")
        box(20, 9, 24, 27, "#ffffff")
        for k in range(4):                                                      # folded corner
            box(20, 5 + k, 21 + k, 6 + k, "#c9d3df")
        for y in (12, 16):
            box(11, y, 21, y + 1.5, "#b8c4d4")
        for (x1, y1), (x2, y2) in (((10, 19), (14, 23)), ((14, 23), (23.5, 12.5))):
            steps = int(max(abs(x2 - x1), abs(y2 - y1)) * 2) + 1
            for i in range(steps + 1):
                x, y = x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps
                box(x - 1.6, y - 1.6, x + 1.6, y + 1.6, "#1b8a3a")
        return img

    def _menu(self) -> None:
        tk = self.tk
        bar = tk.Menu(self.root)
        self.file_menu = file_menu = tk.Menu(bar, tearoff=0)
        file_menu.add_command(label="Choose manifest...", command=self.pick_manifest)
        file_menu.add_command(label="Choose manuscript...", command=self.pick_manuscript)
        file_menu.add_separator()
        file_menu.add_command(label="New manifest...", command=lambda: self.open_manifest_editor(False))
        file_menu.add_command(label="Edit manifest...", command=lambda: self.open_manifest_editor(True))
        file_menu.add_separator()
        file_menu.add_command(label="Save report...", accelerator="Ctrl+S", command=self.save, state="disabled")
        file_menu.add_command(label="Copy report", command=self.copy_report)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.close)
        bar.add_cascade(label="File", menu=file_menu)
        check_menu = tk.Menu(bar, tearoff=0)
        check_menu.add_command(label="Run check", accelerator="F5", command=self.run)
        check_menu.add_command(label="Find in report...", accelerator="Ctrl+F", command=self.show_find)
        check_menu.add_separator()
        check_menu.add_command(label="Larger text", accelerator="Ctrl++", command=lambda: self.zoom(1))
        check_menu.add_command(label="Smaller text", accelerator="Ctrl+-", command=lambda: self.zoom(-1))
        bar.add_cascade(label="Check", menu=check_menu)
        help_menu = tk.Menu(bar, tearoff=0)
        help_menu.add_command(label="Try the example", command=self.load_example)
        help_menu.add_command(label="How to check a book", command=self.show_guide)
        help_menu.add_separator()
        help_menu.add_command(label="About Publishing Checker", command=self.show_about)
        bar.add_cascade(label="Help", menu=help_menu)
        self.root.config(menu=bar)

    def _files_panel(self) -> None:
        ttk = self.ttk
        pad = int(12 * self.scale)
        frame = ttk.Frame(self.root, padding=(pad, pad, pad, int(6 * self.scale)))
        frame.pack(fill="x")
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text="Manifest (.json):").grid(row=0, column=0, sticky="w")
        ttk.Entry(frame, textvariable=self.manifest_display, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=6)
        ttk.Button(frame, text="Browse...", command=self.pick_manifest).grid(row=0, column=2)
        ttk.Button(frame, text="New...", command=lambda: self.open_manifest_editor(False)).grid(
            row=0, column=3, padx=(6, 0))
        ttk.Button(frame, text="Edit...", command=lambda: self.open_manifest_editor(True)).grid(
            row=0, column=4, padx=(6, 0))
        ttk.Label(frame, text="Assembled manuscript:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(frame, textvariable=self.manuscript_display, state="readonly").grid(
            row=1, column=1, sticky="ew", padx=6, pady=(6, 0))
        ttk.Button(frame, text="Browse...", command=self.pick_manuscript).grid(row=1, column=2, pady=(6, 0))

        buttons = ttk.Frame(frame)
        buttons.grid(row=2, column=0, columnspan=5, sticky="ew", pady=(10, 0))
        self.run_button = ttk.Button(buttons, text="Run check", width=14, style="Accent.TButton")
        self.run_button.pack(side="left")
        self.save_button = ttk.Button(buttons, text="Save report...", width=14, state="disabled")
        self.save_button.pack(side="left", padx=(8, 0))
        self.copy_button = ttk.Button(buttons, text="Copy report", width=14, command=self.copy_report)
        self.copy_button.pack(side="left", padx=(8, 0))
        self.progress = ttk.Progressbar(buttons, mode="indeterminate", length=int(180 * self.scale))

    def _banner(self) -> None:
        tk = self.tk
        pad = int(12 * self.scale)
        self.banner = tk.Frame(self.root, padx=pad, pady=int(8 * self.scale))
        self.banner.pack(fill="x", padx=pad, pady=(int(4 * self.scale), int(8 * self.scale)))
        self.banner_title = tk.Label(self.banner, textvariable=self.banner_title_var, anchor="w",
                                     justify="left", font=(self.ui_font, 13, "bold"))
        self.banner_title.pack(fill="x")
        self.banner_detail = tk.Label(self.banner, textvariable=self.banner_detail_var, anchor="w",
                                      justify="left", font=(self.ui_font, 10))
        self.banner_detail.pack(fill="x")
        self.banner.bind("<Configure>", lambda e: self._wrap_banner(e.width))
        self._book_map()

    def _book_map(self) -> None:
        """A strip of coloured blocks, one per chapter (shown after a check)."""
        tk, ttk = self.tk, self.ttk
        self.map_frame = ttk.Frame(self.root)
        ttk.Label(self.map_frame, text="Chapters:").pack(side="left", padx=(0, 6))
        self.book_map = tk.Canvas(self.map_frame, height=int(22 * self.scale), highlightthickness=0,
                                  borderwidth=0, cursor="hand2")
        try:
            self.book_map.configure(background=self.ttk.Style(self.root).lookup("TFrame", "background"))
        except Exception:
            pass
        self.book_map.pack(side="left", fill="x", expand=True)
        self.book_map.bind("<Configure>", lambda _e: self.redraw_book_map())
        self.book_map.bind("<Motion>", lambda e: self.book_map_hover(e.x))
        self.book_map.bind("<Leave>", lambda _e: self.book_map_hover(None))
        self.book_map.bind("<Button-1>", lambda e: self.book_map_click(e.x))

    def _wrap_banner(self, width) -> None:
        try:
            wrap = max(200, int(width) - int(24 * self.scale))
            self.banner_title.configure(wraplength=wrap)
            self.banner_detail.configure(wraplength=wrap)
        except Exception:
            pass

    def _results_panel(self) -> None:
        ttk = self.ttk
        pad = int(12 * self.scale)
        self.paned = ttk.Panedwindow(self.root, orient="horizontal")
        self.paned.pack(fill="both", expand=True, padx=pad)

        nav_frame = ttk.Frame(self.paned)
        self.nav = ttk.Treeview(nav_frame, show="tree", selectmode="browse")
        self.nav.column("#0", width=int(340 * self.scale), stretch=True)
        nav_scroll = ttk.Scrollbar(nav_frame, orient="vertical", command=self.nav.yview)
        self.nav.configure(yscrollcommand=nav_scroll.set)
        self.nav.pack(side="left", fill="both", expand=True)
        nav_scroll.pack(side="right", fill="y")
        for tag, color in NAV_TAGS.items():
            self.nav.tag_configure(tag, foreground=color)
        self.nav.bind("<<TreeviewSelect>>", lambda _e: self.nav_selected())
        self.paned.add(nav_frame, weight=1)

        right = ttk.Frame(self.paned)
        self.find_bar = ttk.Frame(right, padding=(0, 0, 0, 4))
        ttk.Label(self.find_bar, text="Find:").pack(side="left")
        self.find_entry = ttk.Entry(self.find_bar, textvariable=self.find_var, width=30)
        self.find_entry.pack(side="left", padx=4)
        ttk.Button(self.find_bar, text="Next", width=8, command=lambda: self.find_step(1)).pack(side="left")
        ttk.Button(self.find_bar, text="Previous", width=9, command=lambda: self.find_step(-1)).pack(
            side="left", padx=4)
        ttk.Label(self.find_bar, textvariable=self.find_count_var).pack(side="left", padx=6)
        ttk.Button(self.find_bar, text="Close", width=7, command=self.hide_find).pack(side="right")
        self.find_entry.bind("<Return>", lambda _e: self.find_step(1))
        self.find_entry.bind("<Shift-Return>", lambda _e: self.find_step(-1))
        self.find_entry.bind("<Escape>", lambda _e: self.hide_find())

        self._report_widget(right)
        self._comparison(right)
        self.paned.add(right, weight=4)
        self.find_visible = False

    def _report_widget(self, parent):
        box = self._scrolled(parent, wrap="word", padx=int(8 * self.scale), pady=int(6 * self.scale),
                             relief="flat", borderwidth=1, highlightthickness=1)
        box.pack(side="bottom", fill="both", expand=True)
        box.configure(state="disabled")
        # A disabled Text widget does not take keyboard focus on click, so Ctrl+C
        # would not copy a selection; giving it focus keeps it read-only but copyable.
        box.bind("<Button-1>", lambda _e: box.focus_set())
        for tag, options in REPORT_TAGS.items():
            box.tag_configure(tag, **options)
        for tag, options in WELCOME_TAGS.items():
            box.tag_configure(tag, **options)
        ui = self.ui_font
        box.tag_configure("welcome-title", font=(ui, 20, "bold"))
        box.tag_configure("welcome-text", font=(ui, 11))
        box.tag_configure("welcome-step", font=(ui, 12))
        box.tag_configure("welcome-number", font=(ui, 13, "bold"))
        box.tag_configure("welcome-note", font=(ui, 10))
        box.tag_raise("found")
        box.tag_raise("found-current")
        box.tag_raise("sel")
        self.report_box = box
        self.apply_fonts()
        return box

    def _comparison(self, parent) -> None:
        """The comparison card: the selected difference's approved and
        manuscript wording side by side, changed words highlighted."""
        tk, ttk, ui = self.tk, self.ttk, self.ui_font
        frame = self.compare_frame = ttk.Frame(parent, padding=(0, 0, 0, 6))
        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        self.compare_title_var = tk.StringVar()
        ttk.Label(frame, textvariable=self.compare_title_var, font=(ui, 10, "bold")).grid(
            row=0, column=0, sticky="w")
        ttk.Button(frame, text="Hide", width=6, command=self.hide_comparison).grid(row=0, column=1, sticky="e")
        self.compare_texts = {}
        sides = (("expected", "Approved text (Expected)", "#1b6e20", REPORT_TAGS["changed-expected"]),
                 ("actual", "Manuscript (Actual)", "#a8321e", REPORT_TAGS["changed-actual"]))
        for col, (key, title, color, changed) in enumerate(sides):
            pad = (0, 0) if col == 0 else (8, 0)
            ttk.Label(frame, text=title, foreground=color, font=(ui, 9, "bold")).grid(
                row=1, column=col, sticky="w", padx=pad, pady=(4, 2))
            text = tk.Text(frame, height=4, wrap="word", relief="flat", borderwidth=1, highlightthickness=1,
                           padx=8, pady=6, font=(ui, 12), background="#fbfbf8")
            text.grid(row=2, column=col, sticky="nsew", padx=pad)
            text.tag_configure("changed", font=(ui, 12, "bold"), **changed)
            text.tag_configure("absent", foreground="#6b7280", font=(ui, 11, "italic"))
            text.bind("<Button-1>", lambda _e, t=text: t.focus_set())   # read-only but copyable
            text.configure(state="disabled")
            self.compare_texts[key] = text
        self.compare_visible = False

    def _status_bar(self) -> None:
        ttk = self.ttk
        pad = int(12 * self.scale)
        bar = ttk.Frame(self.root, padding=(pad, int(6 * self.scale), pad, int(8 * self.scale)))
        bar.pack(fill="x", side="bottom", before=self.paned)
        self.status_label = ttk.Label(bar, textvariable=self.status_var, anchor="w",
                                      font=(self.ui_font, 10, "bold"))
        self.status_label.pack(side="left", fill="x", expand=True)
        ttk.Label(bar, textvariable=self.hint_var, anchor="e", foreground="#5f6368").pack(side="right")

    def _keys(self) -> None:
        root = self.root

        def bind(sequence, action):
            root.bind(sequence, lambda _e: (action(), "break")[1])
        bind("<F5>", self.run)
        bind("<Control-r>", self.run)
        bind("<Control-s>", self.save)
        bind("<Control-f>", self.show_find)
        bind("<F3>", lambda: self.find_step(1))
        bind("<Shift-F3>", lambda: self.find_step(-1))
        for seq in ("<Control-plus>", "<Control-equal>", "<Control-KP_Add>"):
            bind(seq, lambda: self.zoom(1))
        for seq in ("<Control-minus>", "<Control-KP_Subtract>"):
            bind(seq, lambda: self.zoom(-1))
        bind("<Control-0>", lambda: self.zoom(0))

    # ----------------------------------------------------------- helpers
    def _scrolled(self, parent, **options):
        return self._ScrolledText(parent, **options)

    def pick_manifest(self) -> None:
        path = self.filedialog.askopenfilename(title="Choose the manifest",
                                               filetypes=[("Manifest (JSON)", "*.json"), ("All files", "*.*")])
        if path:
            self.manifest_var.set(path)

    def pick_manuscript(self) -> None:
        path = self.filedialog.askopenfilename(title="Choose the assembled manuscript",
                                               filetypes=[("Word, OpenDocument, text or EPUB", "*.docx *.odt *.txt *.epub"),
                                                          ("All files", "*.*")])
        if path:
            self.manuscript_var.set(path)

    def show(self, text: str) -> None:
        """Show text in the report box, with colour marks and a navigator
        built from it (display only)."""
        self.shown = text
        box = self.report_box
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("1.0", text)
        self.apply_marks(text)
        box.configure(state="disabled")
        self.populate_navigator(text)
        self.hide_comparison()
        if self.find_visible and self.find_var.get():
            self.find_all()
        else:
            self.matches, self.match_index = [], -1

    def apply_marks(self, text: str) -> None:
        lines = text.split("\n")
        try:
            wide = float(self.tk.TkVersion) < 9.0
        except Exception:
            wide = True
        for span in report_view.marks(text)[:MAX_MARKS]:
            self.report_box.tag_add(span.tag, report_view.tk_index(lines, span.start, wide),
                                    report_view.tk_index(lines, span.end, wide))

    def apply_fonts(self) -> None:
        size = self.font_size
        self.report_box.configure(font=(self.mono, size))
        for tag in BOLD_TAGS:
            self.report_box.tag_configure(tag, font=(self.mono, size, "bold"))
        self.report_box.tag_configure("section", font=(self.mono, size + 1, "bold"))
        self.report_box.tag_configure("title", font=(self.mono, size + 1, "bold"))

    def zoom(self, step: int) -> None:
        if step == 0:
            self.font_size = 10
        else:
            sizes = FONT_SIZES
            i = min(range(len(sizes)), key=lambda k: abs(sizes[k] - self.font_size))
            self.font_size = sizes[max(0, min(len(sizes) - 1, i + step))]
        self.apply_fonts()

    def set_status(self, text: str, color: str = "black") -> None:
        self.status_var.set(text)
        try:
            self.status_label.configure(foreground=color)
        except self.tk.TclError:
            pass

    def set_banner(self, style: str, title: str, details: str = "") -> None:
        bg, fg = BANNER_STYLES[style]
        self.banner_title_var.set(title)
        self.banner_detail_var.set(details)
        try:
            self.banner.configure(bg=bg)
            self.banner_title.configure(bg=bg, fg=fg)
            self.banner_detail.configure(bg=bg, fg=fg)
        except self.tk.TclError:
            pass

    def set_save_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self.save_button.configure(state=state)
        try:
            self.file_menu.entryconfigure("Save report...", state=state)
        except self.tk.TclError:
            pass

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
        self.set_save_enabled(False)
        self.set_status(message)
        self.set_banner("stale", "↻  Out of date — run the check again",
                        safe_text(message) + " The report below describes the files as they were.")

    def hint(self, text: str) -> None:
        """A short message at the right of the status bar, cleared after a few seconds."""
        self.hint_var.set(text)

        def reset_hint() -> None:
            if self.hint_var.get() == text:
                self.hint_var.set(DEFAULT_HINT)
        self.later(4000, reset_hint)

    # ---------------------------------------------------------- navigator
    def populate_navigator(self, text: str) -> None:
        nav = self.nav
        try:
            nav.delete(*nav.get_children(""))
        except (self.tk.TclError, TypeError):
            pass
        self.nav_lines = {}
        outline = report_view.outline(text)
        self.draw_book_map(outline.chapters)
        if not (outline.sections or outline.findings):
            return

        def row(parent, label, line, tag, open_=False):
            item = nav.insert(parent, "end", text=label, tags=(tag,), open=open_)
            self.nav_lines[item] = line
            return item

        sections = {e.label: e.line for e in outline.sections}
        if "Summary" in sections:
            row("", "Summary", sections["Summary"], "group")
        if outline.chapters:
            attention = sum(1 for c in outline.chapters if c.status != "ok")
            group = row("", f"Chapters ({len(outline.chapters)}"
                        + (f", {attention} with problems)" if attention else ", all match)"),
                        sections.get("Chapter overview", 1), "group", open_=True)
            for chapter in outline.chapters[:MAX_NAV_ROWS]:
                icon = NAV_ICONS.get(chapter.status, "")
                row(group, f"{icon} {chapter.label}  —  {chapter.detail}", chapter.line,
                    chapter.status or "group")
        for kind, title in (("error", "Errors"), ("difference", "Differences"), ("note", "Notes")):
            items = [f for f in outline.findings if f.kind == kind]
            if not items:
                continue
            group = row("", f"{title} ({len(items)})", items[0].line, "group", open_=kind != "note")
            for f in items[:MAX_NAV_ROWS]:
                row(group, f"{NAV_ICONS[kind]} {f.label}" + (f"  —  {f.detail}" if f.detail else ""),
                    f.line, kind)
            if len(items) > MAX_NAV_ROWS:
                row(group, f"... {len(items) - MAX_NAV_ROWS:,} more: scroll the report", items[MAX_NAV_ROWS].line,
                    kind)
        if "Inputs checked" in sections:
            row("", "Inputs checked (file fingerprints)", sections["Inputs checked"], "group")

    def nav_selected(self) -> None:
        selection = self.nav.selection()
        if selection and selection[0] in self.nav_lines:
            self.jump(self.nav_lines[selection[0]])

    def jump(self, line: int) -> None:
        """Scroll the report so that `line` is at the top, mark it, and show its
        wording side by side when it is a difference with excerpts."""
        box = self.report_box
        index = f"{line}.0"
        box.tag_remove("current", "1.0", "end")
        box.tag_add("current", index, f"{line}.end")
        box.see("end")
        box.see(index)
        self.show_comparison(line)

    def show_comparison(self, line: int) -> None:
        expected, actual = report_view.excerpts(self.shown, line)
        if not (expected or actual):
            self.hide_comparison()
            return
        self.compare_title_var.set(self.shown.split("\n")[line - 1])
        for key, excerpt, absent in (
                ("expected", expected, "(not in the approved text here: the manuscript has it in addition)"),
                ("actual", actual, "(missing from the manuscript)")):
            text = self.compare_texts[key]
            text.configure(state="normal")
            text.delete("1.0", "end")
            if excerpt:
                for piece, changed in report_view.segments(excerpt):
                    text.insert("end", piece, ("changed",) if changed else ())
            else:
                text.insert("end", absent, ("absent",))
            text.configure(state="disabled")
        if not self.compare_visible:
            try:
                self.compare_frame.pack(side="top", fill="x", before=self.report_box.frame)
            except self.tk.TclError:
                pass
            self.compare_visible = True

    def hide_comparison(self) -> None:
        if self.compare_visible:
            try:
                self.compare_frame.pack_forget()
            except self.tk.TclError:
                pass
            self.compare_visible = False

    # ----------------------------------------------------------- book map
    def draw_book_map(self, chapters) -> None:
        self.map_entries = list(chapters)
        try:
            if self.map_entries and not self.map_visible:
                self.map_frame.pack(fill="x", padx=int(12 * self.scale), pady=(0, int(6 * self.scale)),
                                    before=self.paned)
                self.map_visible = True
            elif not self.map_entries and self.map_visible:
                self.map_frame.pack_forget()
                self.map_visible = False
        except self.tk.TclError:
            pass
        self.redraw_book_map()

    def _map_width(self) -> int:
        try:
            return int(self.book_map.winfo_width())
        except Exception:
            return 0

    def redraw_book_map(self) -> None:
        canvas = self.book_map
        canvas.delete("all")
        self.map_hover = None
        height = int(22 * self.scale)
        self.map_layout = report_view.book_map_layout(len(self.map_entries), self._map_width())
        for (x1, x2), entry in zip(self.map_layout, self.map_entries):
            color = MAP_COLORS.get(entry.status, MAP_COLORS[""])
            protected = "[PROTECTED]" in entry.label
            canvas.create_rectangle(x1, 2, x2, height - 2, fill=color, width=2 if protected else 0,
                                    outline="#1f2937" if protected else color)
            number = entry.label.split(".", 1)[0].strip()
            if x2 - x1 >= 9 * max(1, len(number)):
                canvas.create_text((x1 + x2) / 2, height / 2, text=number, fill="#ffffff",
                                   font=(self.ui_font, 8, "bold"))

    def book_map_hover(self, x) -> None:
        index = None if x is None else report_view.block_at(self.map_layout, x, self._map_width())
        if index == self.map_hover:
            return
        self.map_hover = index
        self.book_map.delete("hover")
        if index is None:
            self.hint_var.set(DEFAULT_HINT)
            return
        x1, x2 = self.map_layout[index]
        self.book_map.create_rectangle(x1 - 1, 0, x2 + 1, int(22 * self.scale), outline="#111827", width=2,
                                       tags=("hover",))
        entry = self.map_entries[index]
        self.hint_var.set(f"{entry.label}  \u2014  {entry.detail}  (click to show)")

    def book_map_click(self, x) -> None:
        index = report_view.block_at(self.map_layout, x, self._map_width())
        if index is not None:
            self.jump(self.map_entries[index].line)

    # ------------------------------------------------------------ welcome
    def show_welcome(self) -> None:
        """The first view, before any check: what the program does and how to start."""
        ttk, box = self.ttk, self.report_box
        self.shown = ""                       # nothing to copy or save yet
        box.configure(state="normal")
        box.delete("1.0", "end")
        try:
            if self.icon is not None:
                box.image_create("end", image=self.icon, padx=2, pady=4)
                box.insert("end", "\n")
        except self.tk.TclError:
            pass

        def button(text, command):
            b = ttk.Button(box, text=text, command=command, cursor="hand2")
            self.welcome_buttons.append(b)
            box.window_create("end", window=b, padx=4, pady=2)

        box.insert("end", "Welcome to Publishing Checker\n", "welcome-title")
        box.insert("end", "It checks that your assembled manuscript matches the chapters you approved, word "
                   "for word, and shows exactly where it does not. Your files are only read, never changed.\n",
                   "welcome-text")
        box.insert("end", "1  ", "welcome-number")
        box.insert("end", "Choose a manifest: the list of your approved chapter files, in order.\n", "welcome-step")
        box.insert("end", "     No manifest yet? Make one without typing any code:", "welcome-text")
        button("New manifest...", lambda: self.open_manifest_editor(False))
        box.insert("end", "\n")
        box.insert("end", "2  ", "welcome-number")
        box.insert("end", "Choose the assembled manuscript: the whole book as one .docx, .odt, .txt or .epub file.\n",
                   "welcome-step")
        box.insert("end", "3  ", "welcome-number")
        box.insert("end", "Click Run check (or press F5) and read the result in the coloured banner.\n",
                   "welcome-step")
        box.insert("end", "New here?", "welcome-note")
        button("Try the example", self.load_example)
        button("How to check a book", self.show_guide)
        box.insert("end", "\n")
        box.insert("end", "The example is a short story, \"The Lighthouse Keeper\", assembled with four planted "
                   "mistakes. The guide explains every result in one page.\n", "welcome-text")
        box.configure(state="disabled")
        self.nav_lines = {}
        try:
            self.nav.insert("", "end", text="Chapters and findings appear here after a check.",
                            tags=("placeholder",))
            self.nav.tag_configure("placeholder", foreground="#8a9099")
        except self.tk.TclError:
            pass

    # --------------------------------------------------------------- find
    def show_find(self) -> None:
        if not self.find_visible:
            self.find_bar.pack(side="top", fill="x", before=self.report_box.frame)
            self.find_visible = True
        self.find_entry.focus_set()
        self.find_entry.select_range(0, "end")

    def hide_find(self) -> None:
        if self.find_visible:
            self.find_bar.pack_forget()
            self.find_visible = False
        self.report_box.tag_remove("found", "1.0", "end")
        self.report_box.tag_remove("found-current", "1.0", "end")
        self.matches, self.match_index = [], -1
        self.find_count_var.set("")

    def find_all(self) -> None:
        box = self.report_box
        box.tag_remove("found", "1.0", "end")
        box.tag_remove("found-current", "1.0", "end")
        self.matches, self.match_index = [], -1
        pattern = self.find_var.get()
        if not pattern:
            self.find_count_var.set("")
            return
        count = self.tk.IntVar()
        start = "1.0"
        while len(self.matches) < 10_000:
            index = box.search(pattern, start, stopindex="end", nocase=True, count=count)
            if not isinstance(index, str) or not index:
                break
            end = f"{index}+{count.get()}c"
            box.tag_add("found", index, end)
            self.matches.append((index, end))
            start = end
        if self.matches:
            self.find_step(1)
        else:
            self.find_count_var.set("Not found")

    def find_step(self, step: int) -> None:
        if not self.matches:
            if self.find_var.get() and not self.find_visible:
                self.show_find()
            return
        self.match_index = (self.match_index + step) % len(self.matches)
        start, end = self.matches[self.match_index]
        box = self.report_box
        box.tag_remove("found-current", "1.0", "end")
        box.tag_add("found-current", start, end)
        box.see(start)
        self.find_count_var.set(f"{self.match_index + 1} of {len(self.matches)}")

    # -------------------------------------------------------------- extras
    def copy_report(self) -> None:
        if not self.shown:
            self.hint("Nothing to copy yet.")
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.shown)
        except self.tk.TclError:
            self.hint("Could not use the clipboard.")
            return
        self.hint("Report copied to the clipboard.")

    def load_example(self) -> None:
        manifest = os.path.join(EXAMPLE_DIR, "manifest.json")
        book = os.path.join(EXAMPLE_DIR, "assembled_with_problems.txt")
        if not (os.path.isfile(manifest) and os.path.isfile(book)):
            self.messagebox.showinfo("Publishing Checker", "The example folder is not next to the program.")
            return
        self.manifest_var.set(manifest)
        self.manuscript_var.set(book)
        self.set_status("Example loaded - click Run check.")
        self.set_banner("idle", "Example loaded", "An artificial book with four planted problems. Click Run "
                        "check (F5). Afterwards, try example\\assembled_clean.docx, which passes.")

    def show_guide(self) -> None:
        tk, ttk = self.tk, self.ttk
        win = tk.Toplevel(self.root)
        win.title("How to check a book")
        win.transient(self.root)
        lines = GUIDE.count("\n") + 2
        height = max(12, min(lines, int(self.root.winfo_screenheight() * 0.7 / 18)))   # fits small screens
        ttk.Button(win, text="Close", command=win.destroy).pack(side="bottom", pady=8)
        bar = ttk.Scrollbar(win, orient="vertical")
        text = tk.Text(win, wrap="word", width=78, height=height, padx=12, pady=10, relief="flat",
                       font=(self.ui_font, 10), yscrollcommand=bar.set)
        bar.configure(command=text.yview)
        text.insert("1.0", GUIDE)
        text.tag_add("heading", "1.0", "1.end")
        text.tag_configure("heading", font=(self.ui_font, 13, "bold"), foreground="#1f3a5f")
        # The result table in step 4 is aligned with spaces: show it in a fixed-width font.
        for number, line in enumerate(GUIDE.split("\n"), start=1):
            if line.startswith("      ") and "  " in line.strip():
                text.tag_add("table", f"{number}.0", f"{number}.end")
            elif line.startswith(" " * 20):
                text.tag_add("table", f"{number}.0", f"{number}.end")
        text.tag_configure("table", font="TkFixedFont")
        text.configure(state="disabled")
        bar.pack(side="right", fill="y")
        text.pack(fill="both", expand=True)
        win.bind("<Escape>", lambda _e: win.destroy())

    def show_about(self) -> None:
        self.messagebox.showinfo(
            "About Publishing Checker",
            f"Publishing Checker {__version__}\n\n"
            "Compares an assembled manuscript with the approved chapter files listed in a manifest.\n\n"
            "Works entirely on this computer: no internet, no AI service. It only reads your files; "
            "it writes only when you save a report or a manifest.")

    def open_manifest_editor(self, edit_existing: bool) -> None:
        from .manifest_editor import ManifestEditor
        if self.editor is not None and self.editor.alive():
            self.editor.focus()
            return
        manifest = self.manifest_var.get() if edit_existing else ""
        if edit_existing and not manifest:
            self.messagebox.showinfo("Edit manifest", "Choose a manifest first (Browse...), or click New... "
                                     "to make one.")
            return
        self.editor = ManifestEditor(self, manifest, self.manuscript_var.get())

    def manifest_saved(self, path: str) -> None:
        """Called by the manifest editor after a manifest was saved."""
        self.manifest_var.set(path)
        self.set_status("Manifest saved - click Run check.")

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
        self.started = time.monotonic()
        self.set_save_enabled(False)
        self.run_button.configure(state="disabled")
        self.set_status("Checking... (a long or heavily changed book can take a minute)")
        self.set_banner("busy", "Checking…", "Reading and comparing the files. The window stays usable; "
                        "your files are only read.")
        self.show("Checking...")
        self.root.config(cursor="watch")
        self.start_progress()

        def work() -> None:   # worker thread: no Tk calls here
            try:
                result = run_check(*inputs)
                self.finished.put((inputs, result, render(result), None))
            except Exception as exc:  # reported in the window, never as a pass
                self.finished.put((inputs, None, "", exc))

        threading.Thread(target=work, name="publishing-check", daemon=True).start()
        self.later(self.POLL_MS, self.collect)
        self.later(self.TICK_MS, self.tick)

    def tick(self) -> None:
        """Show the elapsed time while a check runs."""
        if not self.busy:
            return
        seconds = int(time.monotonic() - self.started)
        self.set_status(f"Checking... {seconds} s (a long or heavily changed book can take a minute)")
        self.later(self.TICK_MS, self.tick)

    def start_progress(self) -> None:
        try:
            self.progress.pack(side="right")
            self.progress.start(15)
        except self.tk.TclError:
            pass

    def stop_progress(self) -> None:
        try:
            self.progress.stop()
            self.progress.pack_forget()
        except self.tk.TclError:
            pass

    def collect(self) -> None:
        if self.closing:
            return
        try:
            inputs, result, text, error = self.finished.get_nowait()
        except queue.Empty:
            self.later(self.POLL_MS, self.collect)
            return
        self.busy = False
        self.stop_progress()
        self.run_button.configure(state="normal")
        self.root.config(cursor="")
        if error is not None:  # never show a stale or partial report as a result
            self.show(f"ERROR - the check stopped unexpectedly: {safe_text(repr(error))}\nThis is NOT a pass.")
            self.set_status(STATUS_TEXT[INCOMPLETE], "#b00020")
            self.set_banner(INCOMPLETE, "⚠  CHECK STOPPED UNEXPECTEDLY — this is not a pass",
                            "See the message below. Run the check again; if it repeats, keep the message.")
            return
        if self.current_inputs() != inputs:
            # The selection changed while the check ran: this report describes
            # the previous selection, so it must not be saved as if it were current.
            self.set_status("Files changed while checking - click Run check again.")
            self.show("The selection changed while checking. Run the check again.")
            self.set_banner("stale", "↻  Files changed while checking", "Click Run check again.")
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
        self.set_banner(result.status, *report_view.banner(result, time.monotonic() - self.started))
        self.set_save_enabled(True)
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
        files, and its result is discarded (the worker never touches the window).
        Only an unsaved manifest is asked about: its window would go with this one."""
        if self.editor is not None and self.editor.alive() and self.editor.dirty:
            self.editor.focus()
            if not self.messagebox.askyesno("Discard changes?", "The manifest you are editing is not saved. "
                                            "Close without saving it?", parent=self.editor.win):
                return
        self.closing = True
        for timer in list(self.timers):   # no timer may fire after the window is gone
            try:
                self.root.after_cancel(timer)
            except self.tk.TclError:
                pass
        self.timers.clear()
        # The progress bar runs its own Tcl timer while a check is running; stop it too, or it
        # fires after the window is gone and prints a Tcl error (seen in the console on Windows).
        self.stop_progress()
        try:
            self.root.destroy()
        except self.tk.TclError:
            pass


def main() -> int:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
        from tkinter.scrolledtext import ScrolledText
    except ImportError:
        print("The window needs Tkinter, which is not available in this Python installation.\n"
              "Use the command line instead: python -m publishing_checker MANIFEST MANUSCRIPT",
              file=sys.stderr)
        return 2
    _enable_dpi_awareness()
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"Could not open a window ({exc}). Use the command line instead.", file=sys.stderr)
        return 2
    CheckerWindow(root, tk, filedialog, messagebox, ScrolledText, ttk)
    root.mainloop()
    return 0
