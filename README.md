# publishing-checker

An **offline** checker that compares the chapter files you have **approved** with an **assembled
manuscript** and tells you whether the manuscript's text matches them exactly. It reports:

- missing chapters, chapters in the wrong order, and chapters that appear twice;
- missing, added, changed, moved and duplicated paragraphs (with "expected" and "actual" excerpts);
- any change inside chapters you mark as **protected**;
- inputs it cannot read completely (for example Word tracked changes), as an **ERROR**, never as a pass.

It never edits, renames or moves your files. It runs entirely on your computer: no internet, no AI
service, no cost per check. It needs only Python (standard library, nothing extra to install).

> The checker compares **text only**. A PASS does not mean the book is ready to publish: formatting,
> layout, images, footnotes, headers/footers and citations are not checked. See [Limitations](#10-limitations).

---

## 1. Setup (Windows)

1. If Python 3.10 or newer is already installed, skip this step. Otherwise install it from
   <https://www.python.org/downloads/windows/>. Use the normal installer and keep the default options (they include the "py" launcher and the
   Tkinter window library). You do not need administrator rights if you choose "Install for me only".
2. Download this project (on GitHub: **Code > Download ZIP**). Right-click the ZIP file, choose
   **Extract All...**, and extract it to a folder, e.g. `Documents\publishing-checker`. Run the
   launchers from the extracted folder, not from inside the ZIP (they will tell you if you do).
3. The first time you double-click a launcher, Windows may show "Windows protected your PC",
   because the file came from the internet. Click **More info**, then **Run anyway**.

That's all. Nothing else is installed and no system settings are changed. The launchers use the
`py` launcher if it is present and otherwise fall back to `python`, so either kind of Python
installation works.

## 2. Try the example first

Double-click **`Run Example Check.bat`**. It checks two artificial manuscripts against the example
approved chapters and shows the reports in a window (nothing is saved):

- `example\assembled_clean.docx` gives **PASS**;
- `example\assembled_with_problems.txt` gives **DIFFERENCES**: a duplicated paragraph, a changed
  punctuation mark (an em dash replaced by a hyphen) in the protected chapter 2, a missing paragraph
  in chapter 3, and chapters 2 and 3 in the wrong order.

Excerpt of the second report:

```
RESULT: DIFFERENCES FOUND - the manuscript does not match the approved sources
...
[D2] PROTECTED CHAPTER - Changed passage
    Chapter: "Chapter 2: The Letter" (manifest entry 2)
    Approved paragraph differs in the manuscript.
    Approved source: sources/chapter02.txt, paragraph 2 (line 3)
    Manuscript: assembled_with_problems.txt, paragraph 13 (line 25)
    Expected: "…the lighthouse is yours. Do not sell it [[—]] not for any price.""
    Actual:   "…the lighthouse is yours. Do not sell it [[-]] not for any price.""
    Changed "—" [U+2014] to "-" [U+002D] after "it"
```

`[[ ]]` marks exactly what differs, and each change is listed in words underneath. For
punctuation, spaces and other easily confused characters the Unicode code points are shown, so
look-alikes (curly vs straight quotes, dash vs hyphen) are easy to tell apart.

Near the top of every report, a **chapter overview** gives one line per chapter, for example:

```
CHAPTER OVERVIEW
    1. Chapter 1: The Harbor  -  !! 1 difference
    2. Chapter 2: The Letter [PROTECTED]  -  !! 1 difference
    3. Chapter 3: The Return  -  !! 1 difference, out of order
```

To find a reported paragraph in Word, press **Ctrl+F** and search for a few words from the excerpt.
In the window you can select report text and copy it with **Ctrl+C**.

## 3. Check your own book

1. Put the approved chapter files in a folder (one file per chapter, `.docx` or `.txt`).
2. Write a **manifest** (next section) that lists them in order. Only files listed in the manifest
   count as approved: the checker never guesses from file names, dates or words like "FINAL".
3. Double-click **`Start Publishing Checker.bat`**, choose the manifest and the assembled
   manuscript with the **Browse...** buttons, click **Run check** and read the report.
4. To keep the report, click **Save report...**. It suggests a name next to the manuscript
   (e.g. `My Book - check report.txt`); you can change it.

**Command line** (works without a window, e.g. in PowerShell from the project folder):

```
py -3 -m publishing_checker path\to\manifest.json path\to\manuscript.docx
py -3 -m publishing_checker path\to\manifest.json path\to\manuscript.docx --save-report report.txt
```

(On macOS/Linux use `python3` instead of `py -3`.)

## 4. Manifest format

A manifest is a small UTF-8 JSON text file (edit it with Notepad). Source paths are **relative to the
folder containing the manifest**. Write them with **forward slashes**, e.g. `"sources/chapter01.txt"`:
in a JSON file a single backslash `\` starts a special code, so `"sources\chapter01.txt"` is an error
(the checker explains this if it happens; doubled backslashes `\\` also work). Copy
`example\manifest.json` as a starting point.

```json
{
  "manifest_version": 1,
  "title": "The Lighthouse Keeper (artificial example)",
  "sources_include_heading": false,
  "chapters": [
    {"heading": "Chapter 1: The Harbor", "source": "sources/chapter01.txt", "protected": false},
    {"heading": "Chapter 2: The Letter", "source": "sources/chapter02.txt", "protected": true},
    {"heading": "Chapter 3: The Return", "source": "sources/chapter03.docx", "protected": false}
  ]
}
```

| Setting | Required | Meaning |
|---|---|---|
| `manifest_version` | yes | Always `1`. |
| `sources_include_heading` | yes | `false`: each source file contains only the chapter text, **without** its heading. `true`: each source file **starts with** its exact heading as the first paragraph. The checker verifies this and reports an ERROR if a file does not follow the setting. |
| `chapters` | yes | The chapters **in the expected order**. Each has `heading` (the exact heading paragraph as it appears in the manuscript), `source` (the approved file) and optional `protected` (`true`/`false`, default `false`). |
| `title` | no | Shown in the report. |
| `front_matter_source` | no | An approved file with the text that comes **before the first chapter heading** (title page, dedication, contents page…). Without it, any text before the first heading is reported as added text. A contents page may list the exact chapter headings; this works when the manuscript begins with exactly the approved front matter (otherwise the check stops with an ERROR, because chapter starts would be ambiguous). |
| `txt_paragraph_breaks` | no | How `.txt` files mark paragraphs: `"blank_line"` (default; a blank line separates paragraphs, and single line breaks inside a paragraph are just wrapping) or `"each_line"` (every non-blank line is a paragraph). Applies to all `.txt` inputs. |

Rules: every heading must be different; each chapter needs its own file; unknown or misspelled
settings (e.g. `"protect"`) and repeated settings are errors, so a typo can never silently switch a
check off. Each heading must also not appear as an ordinary paragraph anywhere in the approved
chapter text (otherwise chapter boundaries are ambiguous and the check stops with an ERROR).

**Headings must match exactly**, including quotes and dashes. Word often turns `'` into a curly `’`
while Notepad keeps it straight; if a heading differs only like that, the report says which
character differs. If a chapter heading is two paragraphs (for example `Chapter One` and then the
title `The Harbor`), use the first line as the `heading`; the title line then counts as the first
paragraph of the chapter text, so it must be in the source file (or the source file must start with
both lines when `"sources_include_heading": true`).

## 5. How text is compared

The manuscript must equal: front matter (if any), then for each chapter its heading paragraph followed
by its approved paragraphs. Comparison is **exact, paragraph by paragraph**, after only this
normalization:

1. spaces, tabs, non-breaking and other Unicode spaces, and line breaks inside a paragraph count as a
   single space; spaces at the start/end of a paragraph and blank lines/empty paragraphs are ignored;
2. invisible soft hyphens, zero-width spaces and byte-order marks are ignored;
3. Unicode NFC normalization (an accented letter typed two different ways compares equal).

Everything else counts: wording, spelling, capital letters, punctuation, quote styles, dashes,
hyphens and paragraph breaks (joining or splitting paragraphs is reported). A paragraph that the
approved text legitimately repeats (a refrain, a repeated line) is fine as long as the manuscript
has it the same number of times in the same places; an extra copy is reported as a duplicate.

## 6. Results and exit codes

| Result | Meaning | Exit code |
|---|---|---|
| **PASS** | All headings, order and paragraphs match exactly. | 0 |
| **DIFFERENCES** | The check ran completely and found differences (listed with locations). | 1 |
| **ERROR - CHECK INCOMPLETE** | Something could not be read or checked reliably (missing/unreadable file, bad manifest, unsupported Word feature, ambiguous headings, report not saved…). Never a pass. Any differences found are still listed. | 2 |

Locations: "paragraph N" counts non-blank paragraphs from the start of the file; `.txt` locations
also give line numbers, and table text gives table/row/cell.

## 7. Supported formats

- **`.txt`**: UTF-8 (with or without BOM). Other encodings (UTF-16, ANSI/Windows-1252) are reported
  as errors: in Notepad use *Save As > Encoding: UTF-8*.
- **`.docx`** (read directly from the file; Word is not needed and not used). Read: paragraphs,
  hyperlinks, content controls, field results, tabs/line breaks (as spaces), non-breaking hyphens
  (as `-`). **Tables** are included in reading order, row by row and cell by cell, and a NOTE says so.
- **ERROR (cannot pass)** in a `.docx`: tracked changes (accept or reject them first), hidden text,
  text boxes/shapes with text, footnotes/endnotes, equations, Insert-Symbol characters, automatic
  list/heading numbering, embedded documents, automatic page/date text, and any other text stored
  where the reader does not look. Hidden text and numbering are detected whether they are applied
  directly or come from styles: document defaults, the default paragraph/character style, inherited
  (`basedOn`) styles and table styles. The styles are found through the document's own
  relationships; a styles part that is missing or unreadable is an ERROR. This check is deliberately
  cautious, so a style that switches hidden text on and then off again is still reported.
- **NOTE only** (not text, not checked): pictures, comments, and the presence of fields.
- Not supported: `.doc`, `.rtf`, `.odt`, `.pdf`, `.epub`, "Strict Open XML" `.docx`.

## 8. Saving reports safely

By default nothing is written: the report is only shown. A report is saved only when you ask
(`--save-report FILE.txt`, or **Save report...** in the window), and then:

- it must be a `.txt` file;
- an existing file is never replaced unless you explicitly allow it (`--overwrite-report`, or
  confirming the replace question in the save dialog);
- the manifest, the approved sources and the manuscript can **never** be replaced, even with
  permission (also checked through links and alternative spellings of the same path).

## 9. Running the tests

From the project folder:

```
py -3 -B -m unittest discover -s tests -t . -v
```

The tests build small artificial books in temporary folders (nothing real is used) and cover:
clean pass, missing/duplicated/misordered chapters, duplicated and legitimately repeated paragraphs,
protected changes, whitespace-only variation, wording/punctuation/case changes, paragraph breaks,
front matter, TXT vs DOCX and DOCX vs DOCX, each unsupported DOCX feature, invalid manifests and
files, report-saving safety, exit codes, the example folder, the chapter overview, contents pages,
speed on fully edited chapters, manifest path hints, and the window's button logic (with a stand-in
for Tkinter). `python tools/make_example.py` regenerates the example `.docx` files.

### Verified on Windows

September 27, 2026, on Windows with Python 3.14.7 / Tk 9.0:

- The initial 87-test suite: 85 passed, 2 skipped as expected (creating symbolic links needs extra
  Windows privileges; one test only applies when Tkinter is missing).
- The real Tk window (not a stand-in) was exercised by a program: the clean example gave PASS, the
  problem example gave DIFFERENCES, a missing artificial input gave ERROR, changing a file path
  disabled saving until the check was run again, and the report stayed read-only.
- `Run Example Check.bat` ran successfully, using its fallback to `python` because that machine has
  no `py` launcher.

The expanded 110-test suite was also verified on Windows: 108 passed and the same 2 expected tests
were skipped.

These Windows results are for version 1.0.0. Version 1.1.0 (speed on edited chapters, change
descriptions, chapter overview, contents pages, manifest hints, launcher and window conveniences)
has so far been tested on Linux only.

## 10. Limitations

- Main-body **text integrity only**: not formatting (bold, italics, styles, fonts, all-caps display),
  layout, page breaks, images, headers/footers, footnotes, comments, citations or EPUB validity.
- Text that is present but not visible for formatting reasons (white or tiny text) is compared as
  normal text and not flagged.
- Paragraph structure matters: a heading must be its own paragraph, and in `.txt` files the heading
  must be separated from the text by a blank line (in `"blank_line"` mode).
- A table of contents or back matter in the manuscript is reported as added text unless it is
  included in the approved text (front matter file, or a chapter with its own heading). A Word
  table of contents with page numbers must match the approved front matter exactly, page numbers
  included.
- Field results (cross-references, tables of contents) are compared as last saved by Word.
- The window's visual appearance and the native file dialogs have not been visually verified.
  See "Verified on Windows" above for what has been checked.

## Files

| Path | Purpose |
|---|---|
| `publishing_checker/` | The program (`readers.py`, `manifest.py`, `compare.py`, `check.py`, `report.py`, `saving.py`, `cli.py`, `gui.py`). |
| `example/` | Artificial example: manifest, approved sources, a clean and a problem manuscript. |
| `tests/` | Automated tests and a tiny `.docx` builder for artificial test files. |
| `tools/make_example.py` | Regenerates the example `.docx` files. |
| `Start Publishing Checker.bat`, `Run Example Check.bat` | Double-click launchers for Windows. |
