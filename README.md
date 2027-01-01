# publishing-checker

An **offline** checker that compares the chapter files you have **approved** with an **assembled
manuscript** and tells you whether the manuscript's text matches them, exactly except for the few
documented normalizations (spacing, invisible characters, Unicode composition; see section 5). It
reports:

- missing chapters, chapters in the wrong order, and chapters that appear twice;
- missing, added, changed, moved and duplicated paragraphs (with "expected" and "actual" excerpts);
- changed, missing, added or moved Word footnotes and endnotes;
- the same for the finished **e-book**: an EPUB is checked against the approved chapters too;
- Word (`.docx`), LibreOffice (`.odt`) and plain text (`.txt`) files, in any mix: LibreOffice
  footnotes compare equal with Word footnotes;
- any change inside chapters you mark as **protected**;
- inputs it cannot read completely (for example Word tracked changes), as an **ERROR**, never as a pass.

It never edits, renames or moves your files, and it writes only when you save a report or a
manifest. It runs entirely on your computer: no internet, no AI service, no cost per check. It
needs only Python (standard library, nothing extra to install).

Separately, an **optional AI review** (section 11) can send a manuscript to Claude to look for
consistency problems, claims to verify, departures from your style guide and notes problems. It
is a different command, uses your Anthropic API credits, is advisory only, and never changes the
result of the check above.

> The checker compares **main-body text and Word footnotes/endnotes**. A PASS does not certify formatting, factual
> accuracy, that you listed the right source versions, or that the book is ready to publish.
> Content it does not read (headers/footers, comments, pictures and text inside them) is named in
> the report but not verified. See [What a PASS proves](#what-a-pass-proves-and-what-it-does-not).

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

Double-click **`Run Example Check.bat`**. It checks two artificial manuscripts of a short story,
"The Lighthouse Keeper" (Mara, her late grandfather Tobias, his letter, and a dark lighthouse that
a buyer from the city wants), against its three approved chapters and shows the reports in a window (nothing is saved). In the checker window,
**Help > Try the example** loads the same example:

- `example\assembled_clean.docx` gives **PASS**;
- `example\assembled_clean.epub`, the same story as an e-book, also gives **PASS** (choose it with
  the second **Browse...**);
- `example\assembled_with_problems.txt` gives **DIFFERENCES**: a duplicated paragraph, a changed
  punctuation mark (an em dash replaced by a hyphen) in the protected chapter 2, a missing paragraph
  in chapter 3, and chapters 2 and 3 in the wrong order.

Excerpt of the second report:

```
RESULT: DIFFERENCES FOUND - the manuscript does not match the approved sources
...
[D2] PROTECTED CHAPTER - Changed passage
    Chapter: "Chapter 2: The Letter" (manifest entry 2)
    Approved paragraph differs in the manuscript. Same words; only quote
    marks, apostrophes, dashes or ellipses differ (for example straight and
    curly quotes). Still a difference: punctuation is compared exactly.
    Approved source: sources/chapter02.txt, paragraph 4 (line 7)
    Manuscript: assembled_with_problems.txt, paragraph 22 (line 43)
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
    2. Chapter 2: The Letter [PROTECTED]  -  !! 1 difference (quotes/dashes
       only)
    3. Chapter 3: The Return  -  !! 1 difference, out of order
```

To find a reported paragraph in Word, press **Ctrl+F** and search for a few words from the excerpt.
In the window you can select report text and copy it with **Ctrl+C**.

## 3. Check your own book

1. Put the approved chapter files in a folder (one file per chapter, `.docx` or `.txt`).
2. Double-click **`Start Publishing Checker.bat`** and make a **manifest**, the list of approved
   chapter files in order: click **New...** next to the manifest box (the manifest editor, below).
   Only files listed in the manifest count as approved: the checker never guesses from file names,
   dates or words like "FINAL". (You can also write the manifest by hand: next section.)
3. Choose the assembled manuscript with **Browse...** (a Word, LibreOffice or text file, or the finished EPUB
   e-book), click **Run check** (or press **F5**) and read the result. The window stays usable while it checks (a very long, heavily changed book can
   take a minute); if you change a file choice during a check, run it again before saving.
4. To keep the report, click **Save report...** (**Ctrl+S**). It suggests a name next to the
   manuscript (e.g. `My Book - check report.txt`); you can change it. **Copy report** puts the
   whole report on the clipboard, for example to paste into an e-mail.

![The Publishing Checker window after checking the example with problems: an orange "DIFFERENCES FOUND" banner, a row of three orange chapter blocks, the chapters and differences listed on the left, and difference D2 shown side by side above the report, the approved dash marked in green and the manuscript's hyphen in red](docs/window.png)

*The window after checking the example with problems (screenshot taken on Linux; on Windows the buttons have the Windows look).*

**The window.** It opens on a welcome page with the three steps and buttons for **New
manifest...**, **Try the example** and the guide. After a check, a coloured banner gives the result
at a glance: green PASS, amber PASS (LIMITED COVERAGE), orange DIFFERENCES FOUND, red CHECK
INCOMPLETE, and grey "Out of date" as soon as a checked file changes. Below it, the **book map**
shows one block per chapter (green matches, orange has problems, red incomplete; protected
chapters are outlined): point at a block to see the chapter, click it to go there. The panel on
the left lists the chapters (with a tick or a cross) and every error, difference and note; click
one to jump to it in the report. Selecting a difference also shows its approved and manuscript
wording **side by side** above the report, in a larger font, with the changed words highlighted. In the report, `[[ ]]` marks
what differs: green in the approved text (Expected), red in the manuscript (Actual). **Ctrl+F**
finds text in the report (**F3** for the next match), **Ctrl++** and **Ctrl+-** change the text
size, and **Help > How to check a book** is a one-page guide. All of this only presents the
report: the result itself is decided exactly as on the command line.

**The manifest editor** (**New...** or **Edit...** next to the manifest box, also in the File
menu) makes the manifest without typing any code:

- **Add chapter files...** picks the approved files; they are put in natural order (chapter 2
  before chapter 10). **Move up**/**Move down** and **Remove** fix the order.
- Say whether the chapter files contain only the chapter text (you type each heading) or start
  with their heading. Click a chapter to type its heading exactly as it appears in the manuscript,
  and tick **Protected** for chapters that must not change at all.
- Headings can be filled in for you: from each file's first paragraph, or, if a manuscript is
  chosen in the main window, from the manuscript paragraph just before each chapter's first
  approved paragraph. Filled-in headings are shown in amber. Because the manifest defines what is
  approved, the editor asks you to confirm that you compared headings copied from the manuscript
  with your approved list before it saves them.
- It explains anything that would make the manifest invalid (a missing heading, the same heading
  twice, the same file twice, a missing file) before you save. **Save manifest...** writes
  `manifest.json` with paths relative to it, never over a chapter file or the manuscript, and
  replaces an existing manifest only after you confirm. The new manifest is selected for checking.

**Command line** (works without a window, e.g. in PowerShell from the project folder):

```
py -3 -m publishing_checker path\to\manifest.json path\to\manuscript.docx
py -3 -m publishing_checker path\to\manifest.json path\to\manuscript.docx --save-report report.txt
py -3 -m publishing_checker path\to\manifest.json path\to\book.epub
```

(On macOS/Linux use `python3` instead of `py -3`.)

## 4. Manifest format

The manifest editor writes this file for you. To write or edit it by hand:
a manifest is a small UTF-8 JSON text file (edit it with Notepad). Source paths are **relative to the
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
| `epub_leave_out` | no | E-book pages (file names in the EPUB) whose text is not compared, such as `["cover.xhtml", "copyright.xhtml"]`. Matched exactly; see section 7. The result is then at best PASS (LIMITED COVERAGE). |
| `approved_headers_footers` | no | The exact wording your book's headers and footers may contain, such as `["The Lighthouse Keeper", "A. Writer", "Page"]`; `[]` means "no wording" (page numbers only). See "Headers and footers" in section 5. Without it, headers and footers with words in them are only named (PASS (LIMITED COVERAGE)). |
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

The manuscript must equal, paragraph by paragraph: the approved front matter (if listed), then for
each chapter, in manifest order, its exact heading followed by its approved paragraphs. PASS or FAIL
is decided only by exact equality of the normalized paragraphs. Similarity scores are used only to
choose which paragraphs to show side by side in the report, never to accept a difference.

**Intentional equivalences.** These are the only ways two different inputs can compare equal:

1. **Whitespace.** Every run of Unicode whitespace counts as one space, and whitespace at the start
   and end of a paragraph is ignored. This covers spaces, tabs, line breaks inside a paragraph,
   non-breaking spaces (U+00A0, U+202F), other Unicode spaces (e.g. ideographic space U+3000),
   line/paragraph separators (U+2028/U+2029), NEL (U+0085), vertical tab, form feed and the
   control separators U+001C-U+001F.
2. **Removed invisible characters:** soft hyphen (U+00AD), zero-width space (U+200B) and byte-order
   mark (U+FEFF). Other invisible characters (zero-width joiner U+200D, word joiner U+2060,
   direction marks) are *not* removed and count as differences.
3. **Unicode NFC.** Canonically equivalent text compares equal, e.g. an accented letter stored as one
   character or as a letter plus a combining accent. NFC also equates a few distinct code points
   with the character they are defined as: Kelvin sign U+212A = `K`, Ohm sign U+2126 = `Ω`,
   Ångström sign U+212B = `Å`, and CJK compatibility ideographs = their unified ideographs.
   Compatibility forms (ligatures such as `ﬁ`, full-width letters) are *not* merged.
4. **Empty paragraphs.** Blank lines and empty paragraphs (including ones containing only
   whitespace or the removed invisible characters) are ignored. So the number of blank lines,
   empty paragraphs, page breaks and section breaks between paragraphs is not compared, and a
   scene break made only of blank lines is not checked. Use a visible marker such as `* * *` if
   it matters.
5. **Plain-text wrapping.** In `"blank_line"` mode, a single line break inside a paragraph is
   wrapping and counts as a space.
6. **Word files.** Tabs, line breaks, page and column breaks inside a paragraph count as spaces. A
   non-breaking hyphen counts as an ordinary hyphen-minus `-` (U+002D), and an optional hyphen is
   ignored. Formatting (bold, italics, font, size, colour, highlight, all-caps display) is
   ignored. Hyperlinks are compared by their displayed text, and field results as last saved by
   Word. Content-control text is read as normal text. Table cells are read row by row, left to
   right, each cell paragraph as one paragraph; the table layout itself is not compared.
7. **Native footnotes and endnotes** (version 1.6.0). Note numbers are not compared: Word numbers
   notes automatically, and joining chapters into one book renumbers them. Everything else about a
   note is compared (see "Footnotes and endnotes" below).

Everything else counts: wording, spelling, capital letters, punctuation, quote styles (curly or
straight), dashes and hyphens (apart from the Word non-breaking hyphen above), and paragraph breaks
between non-empty paragraphs (joining or splitting paragraphs is reported). A paragraph that the
approved text legitimately repeats (a refrain, a repeated line) is fine as long as the manuscript
has it the same number of times in the same places; an extra copy is reported as a duplicate.

**Quote and dash style** (version 1.7.1). Typesetting programs, e-book tools and Word's AutoFormat
often turn straight quotes into curly ones, `--` into a dash or `...` into an ellipsis. These are
still differences. But when a changed paragraph has exactly the same words and differs only in
quote marks, apostrophes, dashes or ellipses, the report says so: the finding reads "Same words;
only quote marks, apostrophes, dashes or ellipses differ", the summary counts such differences,
and the chapter overview, the window's banner and its list of differences add "quotes/dashes
only". A change to any word,
or a punctuation mark added, removed or replaced by another kind (for example a dash replaced by a
comma), gets no such label. The label is display only and never changes a result: make the
approved files and the manuscript use the same style, then check again.

**Curly quotes are the house style** (version 1.8.0, Jason's decision). Curly and straight
quotation marks are never treated as equal. When the approved text has curly quotation marks (or
curly apostrophes) and the manuscript has straight ones in their place, the finding also says
"Typography mismatch: straight quotation marks where the approved text has curly ones", and both
texts are shown exactly as written. It is still a difference (`RESULT: DIFFERENCES`, exit 1).
Curly marks in the manuscript where the approved text is straight get only the "quotes/dashes
only" label.

### Headers and footers

By default the words in headers and footers (a running head with the book title, the author's name)
are not compared: the report names them and the result is PASS (LIMITED COVERAGE). To check them,
list the exact wording in the manifest, one entry per header or footer line:

```json
"approved_headers_footers": ["The Lighthouse Keeper", "A. Writer", "Page"]
```

Then every header and footer paragraph of a Word or LibreOffice manuscript must be exactly one of
these entries (letter case, punctuation and quote marks count; tabs count as a space). Anything
else is a **difference** ("Header/footer not approved"), with its place (for example
`header word/header2.xml, paragraph 1`). Page numbers are generated, so they are left out: a footer
`Page 7` matches the entry `Page`. Running heads that Word fills in from the chapter heading
(a STYLEREF field) are also left out. A page-number field must show a number; one that shows
words is not compared. Headers and footers with a picture, a text box, a frame, another field (such
as the document title), hidden words or tracked changes are named as not compared. First-page, left-page and even-page
variants are all compared, even ones a setting hides in Word; hidden LibreOffice headers are not.
Which page shows which header or footer is not checked. `[]` means "no wording": only page
numbers are allowed. The window's manifest editor keeps the list but does not edit it (use
Notepad). Text files and EPUBs have no headers or footers.

## 6. Results and exit codes

Word checks respect preserved spaces at text boundaries and accept ten-digit note IDs.
A note reference inside a field instruction or text in a vertically merged continuation
cell makes the check incomplete. In EPUBs, zero opacity on an element is treated as
hidden text; a stylesheet that can make text transparent limits coverage.

| Result | Meaning | Exit code |
|---|---|---|
| **PASS** | The supported text matches: all headings, the chapter order and every non-empty paragraph, after the documented normalization. No content outside the checked text was detected in the files. | 0 |
| **PASS (LIMITED COVERAGE)** | The supported text matches, **but** the files also contain content that was not checked (pictures/drawings/objects, headers or footers with typed text, comments, symbol fonts, or Word content the checker does not recognise). The report lists it under "Not covered by this PASS". | 0 |
| **DIFFERENCES** | The check ran completely and found differences (listed with locations). | 1 |
| **ERROR - CHECK INCOMPLETE** | Something could not be read or checked reliably (missing/unreadable file, bad manifest, unsupported Word feature such as a linked subdocument or a footnote whose text is missing from the file, ambiguous headings, an input that changed during the check, a report that could not be saved…). Never a pass. Any differences found are still listed. | 2 |

Locations: "paragraph N" counts non-blank paragraphs from the start of the file; `.txt` locations
also give line numbers, and table text gives table/row/cell.

**For scripts (machine-readable behaviour).** Use the exit status: 0 = a PASS of either kind,
1 = differences, 2 = error. The report's last line is exactly one of `RESULT: PASS`,
`RESULT: PASS (LIMITED COVERAGE)`, `RESULT: DIFFERENCES` or `RESULT: ERROR`.
*Compatibility with 1.2.0:* exit statuses are unchanged. A file that 1.2.0 reported as
`RESULT: PASS` while listing content it had not checked now ends with
`RESULT: PASS (LIMITED COVERAGE)`, so a script that compares the last line with `RESULT: PASS`
exactly must also accept the new form (or simply use the exit status). The report also has a new
INPUTS CHECKED section, and the per-chapter overview says "text matches" instead of "OK".
*Changed in 1.3.1:* Word files whose only "unchecked" content was a page-number footer, a symbol
font defined but not applied to any text, or a picture counted twice now give a plain `PASS`
instead of `PASS (LIMITED COVERAGE)`, and pictures/text boxes are no longer counted twice.
*Changed in 1.3.2:* a Word file with a **linked subdocument** (a master document) or a content part
(for example pen ink) now gives `RESULT: ERROR` (exit 2) instead of `RESULT: PASS`, a file over the
safety limits below gives `RESULT: ERROR`, and Word content the checker does not recognise
now gives `RESULT: PASS (LIMITED COVERAGE)` (still exit 0) instead of `RESULT: PASS`. Ordinary
Word files keep their previous results. Exit status 0 means *either* kind of PASS; a caller that
needs complete coverage must also require the last line to be exactly `RESULT: PASS`.
*Changed in 1.4.0:* exit statuses, result lines and report contents are unchanged. Long or
illustrated Word files that the first 1.3.2 safety limits refused with `RESULT: ERROR` are now
checked normally (see Security limits). The window and the manifest editor are new; they
present and prepare checks, and decide nothing themselves.
*Changed in 1.5.0:* results are unchanged. The window adds a welcome page, the book map and the
side-by-side comparison. The example is now a real short story ("The Lighthouse Keeper": Mara,
Jonah, the harbor master Ellery Vance and her late grandfather Tobias); it has the same four
planted problems, but its report quotes different paragraph and line numbers.
*Changed in 1.6.0:* a Word file with **native footnotes or endnotes** is now compared instead of
giving `RESULT: ERROR`: it can give `RESULT: PASS`, `RESULT: DIFFERENCES` or another result like
any other file. A note whose text is missing or unreadable, and the other cases listed under
"Footnotes and endnotes" below, still give `RESULT: ERROR`. Files without notes give the same
results as before. Exit statuses and the four result lines are unchanged. Detailed findings are
also kept for larger edits (see Security limits), and the report's scope line names notes.
*Changed in 1.7.0:* an `.epub` file can be checked (section 7); before, it gave `RESULT: ERROR`
("unsupported file type"). Results for `.txt` and `.docx` files are unchanged.
*Changed in 1.7.1:* results are unchanged. A difference that is only in quote marks, apostrophes,
dashes or ellipses is labelled as such (section 5) in the finding, the summary, the chapter
overview, and the window's banner and list of differences.
*Changed in 1.8.0 (header and footer wording):* with the new manifest setting
`"approved_headers_footers"` (section 5), each header and footer paragraph of a Word or LibreOffice
manuscript is compared with the approved wording: other wording is a difference, and a book whose
headers and footers all match can give a plain PASS. Without the setting, results are unchanged.
*Changed in 1.8.0:* an `.odt` file (LibreOffice Writer) can be checked, as an approved chapter or as
the manuscript (section 7); before, it gave `RESULT: ERROR` ("unsupported file type"). Results for
`.txt`, `.docx` and `.epub` files are unchanged. A manifest may also list e-book pages to leave
out (`"epub_leave_out"`, section 7); such a book gives at best PASS (LIMITED COVERAGE). Manifests
without the setting give the same results as before.

### What a PASS proves, and what it does not

A PASS (of either kind) means all of the following were true **for the file contents read during
the check** (their SHA-256 fingerprints are listed in the report's INPUTS CHECKED section):

1. The manifest was valid (version, settings, unique headings, one file per chapter).
2. The **supported text** of every listed source file, the front matter file (if any) and the
   manuscript was extracted without any detected loss. That means correct encoding and none of:
   tracked changes, hidden text, text boxes, footnotes/endnotes whose text cannot be read,
   linked subdocuments, equations, inserted symbols, automatic numbering, generated page/date text, unreadable styles,
   or Word text stored where the reader does not look. Content outside the supported coverage
   (below), including any element the reader does not recognise, is **not read**. When it is
   detected, the result is PASS (LIMITED COVERAGE) and the content is listed by name.
3. After the normalization in section 5 (so not necessarily byte-for-byte), the manuscript's
   sequence of non-empty paragraphs is exactly the approved front matter, then each chapter's
   exact heading followed by its approved paragraphs, in manifest order. Nothing is missing,
   added, duplicated, moved or changed, so protected chapters are unchanged too.
4. An independent final comparison confirmed the whole manuscript text equals the whole approved
   text. The detailed chapter analysis cannot produce a PASS on its own.
5. No input file changed while it was being checked (each is fingerprinted again at the end).

A PASS does **not** establish:

- that the manifest lists the right, approved versions of the chapters (the manifest is trusted);
- that the files are still the same now: the report identifies the checked bytes;
  saving refuses detected hash changes, but the report is not a live certificate;
- anything about content that is not read: headers and footers (unless their wording is listed in
  `"approved_headers_footers"`), comments, pictures, drawings, charts, SmartArt and embedded
  objects, including text inside them; with the list, which page shows which header or footer;
- formatting or layout: bold/italics, fonts (text in a symbol font such as Wingdings is compared
  as letters, and the result is limited coverage), all-caps display, white or tiny text, paragraph
  marks hidden by formatting, table layout, page/section breaks and empty paragraphs;
- factual accuracy, that field results are up to date (they are compared as last saved),
  spelling, grammar, citations, EPUB or print validity, or readiness for publication.

### Footnotes and endnotes

**Native Word notes** (References > Insert Footnote or Insert Endnote) are compared since version
1.6.0. In the report:

- the place of a note in its paragraph is shown as `[footnote]` (or `[endnote]`), for example
  `The ferry was late again.[footnote]`;
- the note's text is compared as paragraphs right after the paragraph that refers to it, shown as
  `[footnote text] Harbour records, 1890.` (a second paragraph of the same note is
  `[footnote text, continued] ...`), with locations such as "footnote to paragraph 12".

So a changed, missing, added, moved or reordered note is a difference, and so is a footnote turned
into an endnote. The note **numbers** are not compared, so a chapter whose notes are 1-10 on its
own can be notes 31-40 in the assembled book. A note's text gets every check the main text gets
(hidden text, tracked changes, automatic numbering, pictures, unrecognised content). The brackets
are not ordinary text: typing `[footnote]` into a file never matches a real note.

**ERROR (cannot pass)**: a note reference whose text is missing from the file, a notes part that is
missing, stored outside the file, duplicated or malformed, two notes with the same number, a
reference to a separator line, the same note referred to twice, or a note inside a note. Saving the
file again from Word normally repairs these.

**A note on a chapter heading** (for example "This chapter first appeared in ...") is compared when
each chapter file starts with its heading (`"sources_include_heading": true`, or "Each chapter file
starts with its heading" in the manifest editor): the manuscript heading must then carry the same
note as the approved file. The heading is still recognised by its words. When headings come only
from the manifest, a heading with a note cannot be matched; the report explains this ("Heading
with a note") and the check does not pass.

**Notes typed as ordinary paragraphs** (for example a "Notes" section at the end of a chapter, or
numbered note lines) are normal text and are compared like any other paragraph. A chapter whose
approved file has typed notes but whose manuscript has native notes (or the other way round) is
reported as different, because the text differs.

## 7. Supported formats

- **`.txt`**: UTF-8 (with or without BOM). Other encodings (UTF-16, ANSI/Windows-1252) are reported
  as errors: in Notepad use *Save As > Encoding: UTF-8*.
- **`.docx`** (read directly from the file; Word is not needed and not used). Read: paragraphs,
  hyperlinks, content controls, field results, tabs/line breaks (as spaces), non-breaking hyphens
  (as `-`), native **footnotes and endnotes** (section 6). **Tables** are included in reading order, row by row and cell by cell, and a NOTE says so.
- **ERROR (cannot pass)** in a `.docx`: tracked changes (accept or reject them first), hidden text,
  text boxes/shapes with text, footnotes/endnotes whose text cannot be read (section 6), linked
  subdocuments (master documents),
  content parts (for example pen ink),
  equations, Insert-Symbol characters, automatic list/heading numbering, embedded documents,
  automatic page/date text, and any other Word text stored where the reader does not look. Hidden
  text and numbering are detected whether they are applied directly or come from styles: document
  defaults, the default paragraph/character style, inherited (`basedOn`) styles and table styles. The styles are found through the document's own
  relationships; a styles part that is missing or unreadable is an ERROR. This check is deliberately
  cautious, so a style that switches hidden text on and then off again is still reported.
- **Not checked** (the result becomes PASS (LIMITED COVERAGE) and lists it under "Not covered by this PASS"):
  pictures, drawings, charts and embedded objects (including any text in them); headers and footers
  that contain typed text or unrecognized fields (a header or footer holding only recognized page-number
  is not reported, because that text is generated, not written); comments; and symbol fonts that
  are applied to text (directly, through a style in use, or through the document defaults; a
  symbol-font style that no text uses is not reported). Informational notes also mark tables
  (text compared, layout not) and fields (compared as last saved). Word keeps a compatibility copy
  of some pictures and text boxes; each is counted once.
- **Unrecognised content is named, never ignored.** Every element of a Word file's main text is
  either read, skipped because it is known to hold no text (formatting, bookmarks, spelling marks,
  field codes, editing-permission markers and similar, each listed with its reason in
  `publishing_checker/readers.py`), or reported by name with its position, for example
  `{urn:example}note in a paragraph, contains text`. Such content gives PASS (LIMITED COVERAGE).
  Elements from other XML namespaces are never mistaken for Word paragraphs, runs or text, even
  when they have the same names. Word text stored inside unrecognised content is still an ERROR
  ("Omitted text").
- **`.epub`** (version 1.7.0; EPUB 2 or 3, usually the assembled manuscript, so the finished
  e-book is checked against the approved chapters). The checker reads the book's own reading order
  (the spine of its default rendition) and the text of each XHTML document, as paragraphs: each
  paragraph, heading, list item, block quotation and table cell is one paragraph, and a line break
  counts as a space. Report locations name the document, for example
  `paragraph 312 (chapter07.xhtml)`.
  - **ERROR (cannot pass):** a file that is not a valid EPUB, DRM encryption (check the file made
    before DRM is added; scrambled fonts are fine), a reading order that refers to missing,
    repeated or unsupported documents, text that is not UTF-8 or UTF-16, equations (MathML), and
    hidden text (the `hidden` attribute, or `display:none`, `visibility:hidden` or `font-size:0`
    written on the element).
  - **Not checked** (PASS (LIMITED COVERAGE), named in the report): pictures, SVG drawings and media,
    including any text in them; style sheets that can hide or add text (the checker does not apply
    CSS); the bullets and numbers of lists and the quotation marks of `q` elements (the reading
    system adds them); ruby; elements it does not recognise; documents outside the main reading
    order (`linear="no"`); further renditions.
  - Everything in the reading order counts, including the cover text, title, copyright, contents
    and "about the author" pages. List them in the approved text (the front matter file, or a
    chapter entry with its own heading), or the report lists them as added text, or leave them out
    by name with `"epub_leave_out"` (below).
  - **Leaving out e-book pages** (new in 1.8.0). Add a list of page file names to the manifest, as
    the report shows them (for example `paragraph 2 (copyright.xhtml)`):
    `"epub_leave_out": ["cover.xhtml", "copyright.xhtml"]`. Edit the manifest file in Notepad for
    this; the window's manifest editor keeps the list when it saves. Those pages are still read
    and checked for hidden text, DRM and unreadable content, but their words are not compared, so
    the result is at best **PASS (LIMITED COVERAGE)** and the report names each page left out with
    its word count. Names are matched exactly (letter case counts): the file name alone, or its
    path inside the e-book (`Text/cover.xhtml`) when two pages share a name. **ERROR** if a listed
    name is not a page of the e-book, matches more than one page, names a page twice, or if a
    left-out page contains approved chapter text. The list applies only when the manuscript is an
    EPUB; with any other manuscript the report says that nothing was left out.
  - Tried with files made by real programs (version 1.7.1): pandoc 3.1.3 (EPUB 2 and EPUB 3),
    LibreOffice 24.2 (EPUB export) and Calibre 7.6 (its default EPUB) give the expected results;
    see `tests/test_real_tools.py`. Calibre adds a cover picture with the title drawn in it, so its
    EPUB gives PASS (LIMITED COVERAGE) with the picture named.
    One real tool problem showed up: LibreOffice 24.2's EPUB export leaves out a table's header
    row (and list numbers and bullets), and the check reports the header text as missing.
    Vellum, Atticus and Word's own e-book export have not been tried.
  - EPUB notes are links and ordinary text: the note number and the note text are compared where
    the book puts them. A book whose approved Word files use native footnotes is therefore
    reported as different from its EPUB, and the report says why.
- **`.odt`** (version 1.8.0; OpenDocument text, as saved by LibreOffice Writer), as an approved
  chapter file or as the assembled manuscript. Paragraphs, headings, links, fields (as last saved),
  tables (row by row, cell by cell), sections, generated contents pages (as last generated), and
  **footnotes and endnotes**, compared exactly like Word's (section 6), so an `.odt` book can be
  checked against Word chapter files and the other way round. Tabs and line breaks count as spaces.
  - **ERROR (cannot pass):** a damaged file or one that is not a text document, a password, a master
    document (chapters in other files), tracked changes, linked sections or tables, frames, text
    boxes and shapes with text (including picture captions), formulas (LibreOffice Math), fields
    whose shown value is not stored in the file, repeated table rows or cells with text, hidden or
    conditional text (hidden paragraphs, hidden sections, hidden character formatting, conditional
    text, including hiding that comes from styles, inherited styles, the default style and
    conditional styles), automatic list or heading numbering and bullets (also when a paragraph
    style adds them), notes that cannot be read, and any text stored where the reader does not
    look ("Omitted text").
  - **Not checked** (PASS (LIMITED COVERAGE), named in the report): pictures, drawings, charts and
    embedded objects (including any text in them); headers and footers with typed text or pictures
    (page numbers alone are not reported); comments; ruby; elements it does not recognise.
  - Unrecognised content is named, never ignored, exactly as for Word files.
  - As for Word files, formatting is not checked: text coloured like the page, or covered by a
    shape, counts as visible text, and line numbers in the margin are not compared.
  - Tried with files made by LibreOffice 26.2 (version 1.8.0): the example story and the footnote
    book saved as `.odt` give PASS; see `tests/test_real_tools.py`. LibreOffice's plain-text
    import puts a whole `.txt` file into one paragraph with line breaks, so convert from Word or
    type the chapters, not from a `.txt` file.
- Not supported: `.doc`, `.rtf`, `.pdf`, flat `.fodt`, "Strict Open XML" `.docx`.

## 8. Saving reports safely

By default nothing is written: the report is only shown. A report is saved only when you ask
(`--save-report FILE.txt`, or **Save report...** in the window), and then:

- it must be a `.txt` file;
- an existing file is never replaced unless you explicitly allow it (`--overwrite-report`, or
  confirming the application's replacement question after Save As). A replacement is written to a temporary
  file first and then swapped in, so a failed save (disk full, drive removed) leaves the old
  report intact; a failed new save leaves no partial file;
- the manifest, the approved sources and the manuscript can **never** be replaced, even with
  permission (also checked through links and alternative spellings of the same path);
- if save-time SHA-256 verification detects an input changed after the check, the report is
  **not saved**: run the check again. The window also notices edited inputs within a few seconds
  (by size and modification time) and disables **Save report...**.

A manifest saved by the manifest editor goes through the same save procedure (`.json` instead of
`.txt`): it is never written over a chapter file, the front matter or the selected manuscript, and
an existing manifest is replaced only after you confirm.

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
speed on fully edited chapters, manifest path hints, the window's logic (with a stand-in for
Tkinter), paragraph pairing against exhaustive and unbanded reference solutions, input files
changed during or after a check, the qualified PASS wording, an audit of every route to PASS,
Word content the reader does not recognise (linked subdocuments, unknown and foreign-namespace
elements at every position, including tables and content controls), the security limits (each
one lowered to show it is enforced, and realistic long and illustrated books that must fit),
the window's banner, navigator and colour marks, the manifest editor's logic, and native
footnotes and endnotes (renumbered, changed, missing, moved, reordered, typed imitations, broken
notes parts, notes on headings, and every safety check inside note text), and EPUB files (reading
order, markup, hidden text, DRM, pictures, style sheets, lists, broken packages and encodings),
quote/dash-only labelling (never a PASS), and files made by real programs (version 1.7.1):
Word files and EPUBs saved by pandoc 3.1.3, LibreOffice 24.2 and Calibre 7.6 from the example story, including
real footnotes and a footnote changed after saving, a chapter with lists, a picture, a table, a
block quotation and a footnote, and Word files in which LibreOffice wrote a tracked insertion and
deletion, hidden words, a hidden paragraph, a text box (each must give ERROR), a comment and a
header (named as not checked) and an endnote (compared). Those files are in `tests/fixtures/real_tools/`
(the versions are in `TOOLS.txt` there); `tools/make_real_tool_fixtures.py` regenerates them and
needs pandoc, LibreOffice and Calibre, which the tests themselves do not.
`python tools/make_example.py` regenerates the example files.

**Real-window test.** `py -3 -B tools\gui_selftest.py` (Windows) or `python3 -B tools/gui_selftest.py`
opens the actual window and drives it automatically (14 items). It covers invalid then valid input,
responsiveness during a 3-second check, Ctrl+C copying, saving, cancelling, overwriting and refusing
to overwrite an input, input files edited after and during a check, changing the selected file
mid-check, closing the window mid-check, the navigator and the exact position of the colour marks
(with an emoji, which Tk 8.6 and Tk 9 count differently), find, Copy report and text size, and the
manifest editor from adding files to a saved manifest that passes, the welcome page, its example
button and the book map (hover and click), the side-by-side comparison, and an EPUB manuscript
plus a changed Word footnote shown in the comparison card. It uses artificial
files in a
temporary folder whose
path has spaces and non-ASCII characters. It prints PASS/FAIL per item and exits 0 only if all
pass. It cannot judge how the window looks or click the native file dialogs (it supplies their
answers itself).

`python -B tools/benchmark.py` times the check on artificial books in a temporary folder and verifies
each result. Measured on Linux (shared cloud machine, 4 CPUs, Python 3.11), with times varying
between runs as the machine's load changed: a clean 120,000-word book (40 chapters, `.docx` sources
and manuscript) checked in 0.1-0.25 s; with every paragraph edited, 0.55-1.1 s, with all 1,200
changes correctly identified. Versions 1.3.0 and 1.3.1, and later 1.3.1 and 1.4.0, measured back to
back took the same time. A 250,000-word Word manuscript with ordinary direct formatting (about
556,000 XML elements) passed in about 3 s using about 300 MB of memory (version 1.4.0). A
300,000-word book with about ten edits in every paragraph took about 12 s (version 1.3.0; the
window stays responsive meanwhile). Version 1.5.0 changes only the window and the example, not
the check. Version 1.7.0 adds the same book as an EPUB: clean, about 0.1 s; every paragraph
edited, about 0.5 s with all 1,200 changes listed. Version 1.6.0 adds two scenarios with 400 footnotes (10 per chapter): the clean book
checked in about 0.2 s, and with every footnote edited all 400 changes were listed in about 0.2 s.
Times on other computers will differ.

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

These Windows results are for version 1.0.0. The automated tests of the 1.3.2 security revision
were also run on Windows (see Security limits below). Versions 1.1.0 to 1.7.1 have **not yet been
verified on Windows by hand**: the launchers, the real window with its background check, the
manifest editor, the native file dialogs, and Windows paths.

For versions 1.5.0 to 1.7.1 the real window was tested on **Linux** with `tools/gui_selftest.py` on a virtual
display, with both Tk generations: Python 3.12.3 with Tk 8.6.14, and Python 3.14.6 with Tk 9.0.3
(the Tk generation of current Windows Python installers). All items passed on both (14 in 1.7.0 and 1.7.1), and the
longest pause of the window during a 3-second check was about 25 ms. This is evidence for the
window logic, not for Windows.

A click-by-click Windows checklist (launchers, tests, native dialogs, clipboard, saving, changed
files, closing mid-check, Unicode and long paths, cloud-storage files, the manifest editor) is in
`WINDOWS-CHECKLIST.md`.

**To verify on Windows** (about five minutes), in the extracted folder:

1. Double-click `Run Example Check.bat`: expect PASS (exit 0), then DIFFERENCES with 4 findings.
2. In Command Prompt: `py -3 -B -m unittest discover -s tests -t .` (or `python` instead of
   `py -3`): expect OK, with skips only for the missing-Tkinter test, the two Unix-only tests
   and (without Developer Mode) symbolic links.
3. `py -3 -B tools\gui_selftest.py`: expect "14 passed, 0 failed".
4. Double-click `Start Publishing Checker.bat`. Check the example: Browse to `example\manifest.json`
   and `example\assembled_clean.docx`, click Run check, select some report text and press Ctrl+C
   (paste it into Notepad), click Save report..., Cancel, Save again, confirm that the native
   dialog works and the file is written. Close the window while a check is running.

## 10. Limitations

- **Text integrity only** (main text and Word footnotes/endnotes): not formatting (bold, italics,
  styles, fonts, all-caps display), layout, page breaks, images, headers/footers, note numbering or
  numbering style, comments, citations, or whether an EPUB is valid for a store (use the store's
  own checker, such as EPUBCheck, for that).
- Text that is present but not visible for formatting reasons (white or tiny text) is compared as
  normal text and not flagged.
- Paragraph structure matters: a heading must be its own paragraph, and in `.txt` files the heading
  must be separated from the text by a blank line (in `"blank_line"` mode).
- A table of contents or back matter in the manuscript is reported as added text unless it is
  included in the approved text (front matter file, or a chapter with its own heading). A Word
  table of contents with page numbers must match the approved front matter exactly, page numbers
  included.
- Field results (cross-references, tables of contents) are compared as last saved by Word.
- The check trusts the manifest: it cannot tell whether the listed files are the right versions.
- Content that is not read (headers/footers, comments, pictures and text inside them) is named in
  the report but not compared. Word footnotes and endnotes are compared (section 6); a footnote
  that is typed in one file and inserted with References in the other is reported as different.
- Very short paragraphs that were heavily rewritten may be shown as one missing and one added
  paragraph instead of as a change. They are still reported as differences.
- Which approved paragraph is shown next to which manuscript paragraph is chosen by an alignment
  that is exact (maximum total similarity of order-preserving pairs) for blocks of up to about
  500 x 500 paragraphs. Larger blocks are searched only near the diagonal, so far-shifted pairs may be
  shown as missing + added. This affects only how differences are described, never PASS or FAIL.
- The window notices edited input files by size and modification time every 2 seconds; saving
  always re-checks the exact SHA-256 fingerprints.
- Word files and EPUBs from pandoc, LibreOffice and Calibre have been tried (sections 7 and 9),
  including LibreOffice's Word markup for tracked changes, hidden text, text boxes, comments,
  headers and endnotes; files saved by Microsoft Word itself, and EPUBs from Vellum or Atticus,
  have not.
- The window's visual appearance and the native file dialogs have not been visually verified.
  See "Verified on Windows" above for what has been checked.

## 11. Optional AI review (uses your API credits)

The AI review reads a manuscript with the checker's own readers and asks Claude to point out:

| Check | What it looks for |
|---|---|
| `consistency` | Names, dates, ages, numbers, timelines, terms and cross-references that disagree within the book, and a story or quotation told twice. |
| `claims` | Specific factual claims (dates, statistics, quotations, historical or scientific statements) that look wrong, are stated too confidently, or have no note, and what to verify. It flags them for checking; it does not settle them. |
| `voice` | Passages that break the rules of a style guide you name (for example your book guide or voice standard). Needs `--guide`. |
| `notes` | Note markers without notes (and the reverse), numbering gaps, notes that do not support their sentence, incomplete or inconsistent citations, and quotations or statistics with no note. |

It is **advisory only**: nothing it says is a PASS or a failure, it never edits a file, and the
ordinary check (`Start Publishing Checker.bat`, `python -m publishing_checker`) does not use it
and gives exactly the same results as before. Every quote Claude gives is looked up in the
manuscript; a quote that is not there is marked "NOT FOUND in the manuscript: check this item by
hand", so an invented quote cannot pass as real.

### Setup (once)

1. In a Command Prompt: `py -m pip install anthropic` (the official Anthropic library; the
   ordinary check still needs nothing extra).
2. Make an API key in the Claude Console (console.anthropic.com, your API account, which is
   separate from claude.ai) and put it in a user environment variable named
   **`BACKGROUND_ANTHROPIC_API_KEY`** (Windows: Start, type "environment variables", "Edit
   environment variables for your account", New). Use this name, **not** `ANTHROPIC_API_KEY`: a
   system-wide `ANTHROPIC_API_KEY` would make Claude Code on the same PC bill your API credits
   instead of your Claude plan. The program never stores the key. Without this variable it sends
   nothing: it never looks for another key.

### Running it

- Double-click **`AI Review.bat`**, drag the manuscript (and, if you want the voice check, your
  style guide) into the window, and type the most you want to spend (Enter means $5). It shows the
  plan and the most it can cost, and asks before anything is sent.
- Command line, for example:

  ```
  py -3 -B -m publishing_checker.ai_review MyBook.docx --guide "Book Guide.docx" --dry-run
  py -3 -B -m publishing_checker.ai_review MyBook.docx --guide "Book Guide.docx" --max-dollars 10
  ```

- In the background (no question asked, for example from Task Scheduler), add `--yes` and save
  the review to a file: `... MyBook.docx --yes --max-dollars 10 --save-report review.txt`.

Options: `--checks consistency,claims,voice,notes` (default: all; `voice` is left out without
`--guide`), `--model` (default `claude-opus-5-5`; `claude-sonnet-5-5` and `claude-haiku-5-5` cost
less), `--effort low|medium|high|xhigh|max` (default `medium`; higher is more thorough and costs
more), `--max-dollars` (default 5, at most 100), `--dry-run`, `--yes`, `--save-report`,
`--overwrite-report`. The review is saved with the same protections as checker reports (never over
the manuscript or the guide, and not if the manuscript changed during the review).

### Money

- One request is sent per check; the manuscript is sent once per check, and from the second check
  on it is read from the API's cache at a small part of the price.
- **Spending cap:** before every request the program adds the most that request could cost (all
  input at the cache-writing price, every allowed answer token used) to what has been spent. If
  that would go over `--max-dollars`, the request is not sent and the review says which checks
  were skipped. The real cost is shown for each check and in total.
- **Monthly cap:** the review shares one month with the shot list maker, the sync pitch kit and Draft
  Stills. Their usage log (`.claude-credit-tools\usage.jsonl` in your user folder) gets a line for every
  paid check, and `monthly_cap_usd` in their `config.toml` (150 when it is not set) stops all of
  them. `--monthly-cap` sets another amount for one run. If that log cannot be read, nothing is
  sent. A request that broke off keeps counting at the most it could have cost.
- `--dry-run` shows the requests, the expected and highest costs and this month's spending, without
  sending anything and without a key.
- If a check is declined by the API's safety filter, it is retried automatically on an older
  Claude model (the API's "fallbacks" setting), and the review names the model that answered. Both
  tries are charged, so both are counted before anything is sent.
- The largest manuscript it sends is about 850,000 tokens (roughly 2.5 million characters).

Exit status: 0 all requested checks done, 1 some checks skipped, declined or cut short, 2 error.
The last line is `AI REVIEW: n item(s), advisory only`.

## Files

| Path | Purpose |
|---|---|
| `publishing_checker/` | The program: reading (`readers.py`, `opc.py`, `notes.py` for Word notes, `odt.py` for LibreOffice files, `epub.py` for e-books), limits (`limits.py`, `docx_limits.py`, `work_budget.py`), the manifest (`manifest.py`), comparison (`compare.py`, `check.py`, `typography.py` for the quote/dash label), the report (`report.py`, `presentation.py`), saving (`saving.py`, `safe_directory.py`, `windows_directory.py`), the command line (`cli.py`) and the window (`gui.py`, `report_view.py`, `manifest_editor.py`, `manifest_builder.py`). |
| `example/` | Artificial example: manifest, approved sources, a clean manuscript (Word and EPUB) and a problem manuscript. |
| `docs/window.png` | Screenshot of the window, shown in this README. |
| `tests/` | Automated tests and tiny `.docx`, `.odt` and `.epub` builders for artificial test files; `tests/fixtures/real_tools/` holds files made by pandoc, LibreOffice and Calibre from the example story. |
| `tools/make_real_tool_fixtures.py` | Regenerates `tests/fixtures/real_tools/` (needs pandoc, LibreOffice and Calibre; developers only). |
| `tools/make_example.py` | Regenerates the example `.docx` and `.epub` files. |
| `tools/benchmark.py` | Times the check on artificial books (temporary folder only) and verifies the results. |
| `tools/gui_selftest.py` | Drives the real window automatically (temporary folder only) and prints PASS/FAIL per item. |
| `WINDOWS-CHECKLIST.md` | Click-by-click Windows verification steps for a release candidate. |
| `CLAUDE.md` | Project status, scope, commands and evidence for maintainers (and AI assistants). |
| `Start Publishing Checker.bat`, `Run Example Check.bat` | Double-click launchers for Windows. |
| `publishing_checker/ai_review.py`, `AI Review.bat` | The optional AI review (section 11) and its launcher. |
| `publishing_checker/creditcore.py` | Prices, caps and the shared usage log for the AI review: an identical copy of the file in shotlist-maker and sync-pitch-kit. |


## Security limits (1.3.2, revised in 1.4.0)

Report values display control and directional-formatting characters as visible
Unicode escapes. This applies to the console, window report and saved report;
comparison still uses the original normalized text, never the escaped display.
GUI error, success and confirmation messages apply the same display protection.

Inputs must be regular files. The reader checks size before allocation and also
bounds bytes actually read, including files that grow during the read. Limits:
256 MiB per DOCX (pictures included), 8 MiB per TXT, 1 MiB manifest, 256 chapters;
4 million text characters and 30,000 paragraphs per document; 1 GiB, 8 million
characters and 60,000 paragraphs across a check. An exceeded input limit is ERROR,
never PASS, and the report names the file.

DOCX ZIP directories are checked before indexing: at most 1,024 members and a
2 MiB central directory. Duplicate names, ZIP64/multi-disk archives, inconsistent
metadata, declared expansion over 1 GiB, or compression ratios over 200:1 are
rejected. Only XML parts are ever decompressed; pictures are counted, never
expanded. Consumed XML is limited to 64 MiB total, 1,000,000 nodes, 8 million text
characters and depth 64. Individual parts are capped at 48 MiB (styles.xml: 2 MiB;
relationships: 256 KiB). Parsing uses about 300 bytes of memory per node, so the
node limit keeps memory near 300 MB while fitting a 250,000-word manuscript with
ordinary Word formatting. *Changed in 1.4.0:* the first 1.3.2 limits (32 MiB per
DOCX, 64 MiB per check, 200,000 nodes, 12 MiB per part) refused an ordinary
120,000-word formatted book and Word files with a few dozen photos. DTD/entity declarations are rejected. Parsed parts and
relationship lists are cached; repeated header/footer targets are inspected once.
Oversized headers/styles cannot silently become a limited-coverage PASS.
Word style properties are parsed once into compact records, and inherited values
are cached by the effective style. Each style is limited to 4,096 XML elements.

The reader requires one exact supported internal Word main-part relationship,
the matching content type, and a single correctly named document/body root.
Nested, duplicate, spoofed and ambiguous relationships fail closed. Linked
subdocuments and content parts produce ERROR; graphical header/footer content
produces LIMITED COVERAGE even without literal text.

Detailed comparison shares a finite work budget and a 15-second diagnostic
deadline, with a preflight bound on each sequence comparison and paragraph token
analysis. When that budget is reached, partial diagnostics are discarded and the
complete ordered text is compared exactly. Differences still give DIFFERENCES;
identical text can pass. The report identifies the omitted chapter diagnostics.
The deadline is checked between bounded operations, not a hard process timeout.
*Changed in 1.6.0:* the total work estimate may reach 400 million units (was 60
million). The estimate is about 100 times the real work; a 160,000-word book with
800 footnotes, every one edited, needed 290 million units, 2.5 s and 13 MB, and
used to fall back to the whole-text comparison (first difference only). The
deadline and the per-comparison bounds are unchanged.

Footnote and endnote parts are found only through the document's own
relationships and use the same XML budgets. Only notes that the main text refers
to are read, as Word shows only those.

Report saving requires a private destination directory and uses pinned directory
handles and relative file operations on Windows and supported Linux filesystems. Replacing an existing
report remains explicit; the final rename is atomic, but is not an atomic
compare-and-swap of the destination identity.
Parent replacement cannot redirect writes into a different directory. Symlink /
junction / other reparse components and Windows device/stream names are refused;
Windows network/device paths are not supported for saving. If safe handles cannot
be established, saving fails without an unsafe fallback. If a folder is renamed
concurrently, operations remain in the originally opened directory. Use a stable
folder to ensure that the returned path still names the report afterwards.
GUI replacement consent is explicit and bound to the observed target identity,
size and modification time; detected target changes are rejected before replacement.
Windows overwrite checks owner, group, DACL and integrity label before writing
and again before replacement. File-specific permissions that a new file would
not preserve, and EFS-encrypted targets, are refused: use a new report name.
POSIX overwrite preserves owner/group/mode and refuses extended metadata it
cannot preserve. Source files reached through links cannot be save targets.

Hostile shared destinations are refused. On supported Linux filesystems the directory and existing
report must belong to the current user, must not grant group/other write access,
and must have no extended permissions that the checker cannot preserve. Saving
supports ext2/3/4, XFS, Btrfs and tmpfs, whose native Linux ACLs are exposed through
the checked xattr interface. Other POSIX systems and unknown/network/FUSE/stacked
filesystems are refused because their ACL models have not been established.
Reading/checking inputs does not depend on this output-filesystem restriction. Windows
requires the owner and effective mutation rights to be restricted to the current
account, SYSTEM and administrators; unfamiliar permission structures fail closed.
These identities are trusted. Concurrent malicious changes by the same account,
an administrator or software running as that account are outside the safety
boundary. Do not save into a folder actively rearranged by another program.
The written file handle stays open through publication. Windows denies other
write/delete opens and renames through that original handle; POSIX verifies its
identity before rename. POSIX metadata opens are nonblocking and regular-file-only.

Both interfaces pass the exact checked input hashes into the shared save operation.
New reports, as well as replacements, are written under an unpublished temporary
name. The saver revalidates inputs before writing and before publication; detected
changes remove the temporary file and preserve any original report. Windows holds
input files against write/delete opens and their ancestor directories against
renaming through publication. On Linux verification is point-in-time and cannot
stop unrelated writers: use stable inputs. Reports record the checked hashes,
and do not certify that the files remain unchanged after publication.

DOCX accepts only stored or DEFLATE members. Other compression methods, including
LZMA and BZIP2, are refused before decoder construction; output-size budgets alone
do not constrain every decoder's internal allocation.

The window rechecks input hashes around its watcher baseline before accepting a
worker result. Selected paths have escaped read-only displays; raw paths remain
unchanged for file access. Unsafe basenames receive a neutral report-name
suggestion. Header/footer fields default to limited coverage; only PAGE,
NUMPAGES, SECTIONPAGES and STYLEREF "Heading 1" through "Heading 9" (optionally
with the MERGEFORMAT switch) are excluded as generated furniture. Their cached
contents are not independently verified. Nested/malformed fields are unchecked,
and no field instruction is executed or external content fetched.

Verification for this security revision: Python 3.14.7 on Windows, 271 tests run,
267 passed and 4 platform skips (two POSIX cases, unavailable symlink creation,
and the missing-Tkinter case). The suite includes actual Windows parent-directory
substitution, junction rejection, and a real restrictive DACL on a synthetic
file, shared-directory refusal, and blocked write/delete/rename attempts against
the original report handle. Encryption refusal uses a simulated encrypted-file flag. GUI wiring uses
stand-ins; this is not a
claim of visual testing or native Save As dialog testing. POSIX handle operations
have dedicated tests but were not executed on this Windows host.
