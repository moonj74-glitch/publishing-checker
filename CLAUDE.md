# CLAUDE.md: Publishing Checker project notes

Read this before changing anything. It records the scope, the current status, how to verify a
change, and what is still open. Keep it current: update it in the same change as the code.

## What this is

An offline checker for one nontechnical Windows user (Jason). It compares the approved chapter
files listed in a JSON manifest (`.txt` / `.docx`) with an assembled manuscript, and reports
`RESULT: PASS`, `RESULT: PASS (LIMITED COVERAGE)`, `RESULT: DIFFERENCES` or `RESULT: ERROR`
(exit 0 / 0 / 1 / 2). It has a command line, a Tkinter window with a manifest editor, two Windows
`.bat` launchers, an artificial example, tests and tools. The user-facing documentation is
`README.md`; Windows verification steps are in `WINDOWS-CHECKLIST.md`.

## Rules that do not change

Pre-install review: see README section 6 and tests/test_publishing_attack_2.py. The old
test_inline_elements_that_are_read expects a space after “stern” without xml:space="preserve";
LibreOffice renders “sternlink”. Keep the fixture unchanged pending author review.

- The check itself: Python standard library only. No network access at runtime, no AI service, no
  installer. The optional AI review (1.9.0, `ai_review.py`, asked for by Jason on 2026-12-10 so his
  monthly API credits get used) is a separate command: no checker module imports it, it never
  changes a check result, it needs the `anthropic` package only for a real run, and its tests mock
  the API. Never let the check depend on it. Its key comes only from `BACKGROUND_ANTHROPIC_API_KEY`,
  and its spending goes through `creditcore.py` (an identical copy of the one in shotlist-maker and
  sync-pitch-kit: change all three together) into the usage log and monthly cap they share. That
  log is the one file the review writes besides a report the user asks for.
- Inputs are only read, never edited, renamed or moved. A report (or a manifest from the editor)
  is written only on request, never over an input (checked through links and alternative
  spellings), atomically when replacing, and an existing file is replaced only after explicit
  consent. Nothing else is written (no settings or recent-files store).
- Never a false PASS. Anything that cannot be read completely is an ERROR. Detected content that is
  not compared makes the PASS "LIMITED COVERAGE" and is named in the report. Every route to PASS
  goes through the final whole-text comparison (`consistency_guard`) and the input fingerprints.
- The window only presents: the banner, navigator and colour marks are read from the result and
  the report text (`report_view.py`) and never decide anything.
- The manifest is trusted, so the editor never decides what is approved: the user picks the files
  and confirms headings; headings copied from the manuscript need an explicit confirmation.
- Compatibility: `manifest_version` stays 1; exit statuses 0/1/2 and the four `RESULT:` last lines
  stay as they are. Exit 0 means **either** kind of PASS; a caller that needs full coverage must
  require the last line to be exactly `RESULT: PASS`. Document any result change in README
  section 6 ("Changed in ...").
- Tests and tools use artificial files in temporary folders only. Never use real manuscripts or
  personal files, and never write into `example/` except through `tools/make_example.py`.
- Security limits bound memory and work but must fit real books (see "Limits" below). Lowering a
  limit needs a measurement against realistic Word markup, not only paragraph counts.

## Code map

| File | Role |
|---|---|
| `publishing_checker/readers.py` | Reads `.txt` and `.docx`. The DOCX reader is namespace-aware: every element of the main text is read, skipped with a reason (`METADATA_REASONS`), reported by the feature scan (`REPORTED_REASONS`: ERROR or NOT_CHECKED), or recorded as unrecognised (`_DocxExtractor.unrecognised`, which gives a named NOT_CHECKED). A `w:t` that was not consumed is the "Omitted text" ERROR. Notes (`_load_notes`, `_DocxExtractor.note`): each referenced note is read with the same extractor right after its body paragraph; the feature scan and the omitted-text backstop cover the body plus every referenced note; note problems are the "Native footnotes/endnotes" ERROR. |
| `publishing_checker/notes.py` | How native footnotes/endnotes appear in compared text (1.6.0): `reference()` marks a note's place, `prefix()` starts its text paragraphs, both wrapped in U+200B (which `normalize` removes from all input, so typed text cannot imitate a note); `display()` shows them as plain brackets (used by `safe_text` and `_show`); `plain()` recognises a heading that carries a note. |
| `publishing_checker/epub.py` | EPUB reader (1.7.0): mimetype, DRM (`encryption.xml`, font obfuscation allowed), container, package, spine of the default rendition; each XHTML document tokenized by `html.parser` (no DTD/entities) into paragraphs (`BLOCK` ends one, `INLINE` is read, `SKIP` is not text), charged to the shared `XMLBudget`. ERROR: invalid package, DRM, bad spine, encoding, MathML, hidden text (attribute or inline style). NOT_CHECKED: media/SVG, risky CSS (`CSS_RISK`), lists, `q`, ruby, unknown elements, `linear="no"` documents, extra renditions. Manuscript only: the manifest's `epub_leave_out` pages (`_match_leave_out`: exact full path, package path or file name, each matching exactly one spine document, else ERROR) are parsed with every check but not compared (NOT_CHECKED, never a plain PASS); `check.py` gives ERROR when a left-out page holds approved chapter text. |
| `publishing_checker/odt.py` | OpenDocument text reader (1.8.0), built like the DOCX reader: package checks (mimetype, master document, password, one `office:text`); every body element is read (`block`, `inline_child`), skipped because it holds no visible text (`MARKERS`, `DECLARATIONS`), reported (ERROR or NOT_CHECKED) or recorded as unrecognised; `missed()` is the "Omitted text" backstop over every text node and tail not read and not inside a reported element (`accounted`). `_Styles` resolves `text:display` hiding and `style:list-style-name` numbering through automatic, common and default styles, parents and `style:map` conditions. Notes use `notes.py` and `readers._with_note_marks`, so `.odt` and `.docx` notes compare equal. |
| `publishing_checker/normalize.py` | The documented text normalization (README section 5). |
| `publishing_checker/typography.py` | Display only (1.7.1): `style_only()` says whether a changed paragraph differs only in quote marks, apostrophes, dashes or ellipses; `compare.py` sets `Finding.style_only`, and the report, overview, banner and navigator name it (the navigator reads only the finding's message, never the quoted text). Never makes texts equal. 1.8.0 (Jason's rule, curly quotes are the house style): `straight_for_curly()` adds `QUOTE_MISMATCH` to the message when a curly quotation mark or apostrophe of the approved text is straight in the manuscript. |
| `publishing_checker/manifest.py` | Manifest parsing and validation. |
| `publishing_checker/findings.py` | Finding records and severities (ERROR, DIFFERENCE, NOTE). A NOTE of kind `NOT_CHECKED` ("Not checked", defined in `readers.py`) turns a PASS into PASS (LIMITED COVERAGE). |
| `publishing_checker/compare.py`, `work_budget.py` | Paragraph alignment (exact DP up to 250,000 cells, banded beyond) and change descriptions, under a bounded diagnostic work budget. Similarity only chooses what to show; it never decides PASS. |
| `publishing_checker/check.py` | Orchestration, statuses, exit codes, input fingerprints (`InputRecord`, `changed_inputs`), the final whole-text guard. |
| `publishing_checker/report.py`, `presentation.py` | Report text (headline, INPUTS CHECKED, overview, findings, last line); control and direction-formatting characters are shown as visible escapes (display only). |
| `publishing_checker/saving.py`, `safe_directory.py`, `windows_directory.py` | Safe saving: private destination folders, pinned directory handles, atomic publication, inputs re-verified before writing and before publication. `save_report(..., extension=".json")` saves manifests from the editor with the same protections. |
| `publishing_checker/limits.py`, `docx_limits.py`, `opc.py` | Resource limits (file sizes, characters, paragraphs, ZIP and XML budgets) and strict Word package validation. An exceeded limit is ERROR, never PASS, and names the file. |
| `publishing_checker/cli.py` | Command line. |
| `publishing_checker/gui.py` | The window: worker thread + queue polled with `root.after`; timers cancelled on close; 2-second input watcher; saving re-checks SHA-256. Welcome page, banner, book map, navigator, colour marks, side-by-side comparison card, find, Copy report, text size, menu, shortcuts, DPI awareness on Windows, an icon drawn at 16-64 px. Test hooks: the first three `StringVar`s are manifest, manuscript, status; buttons "Run check" and "Save report..." get their commands through `configure`; exactly one `insert` per `show`. |
| `publishing_checker/report_view.py` | Pure functions: navigator outline, colour marks, banner text, book-map layout (`book_map_layout`, `block_at`) and comparison excerpts (`excerpts`, `segments`) from a result/report; `tk_index` converts columns for Tk 8.6 (characters above U+FFFF count twice) and Tk 9. |
| `publishing_checker/manifest_builder.py`, `manifest_editor.py` | Manifest editor logic (draft, validation in plain words, relative paths, heading suggestions) and its window. |
| `tests/fixtures/real_tools/`, `tools/make_real_tool_fixtures.py` | Files made by pandoc 3.1.3, LibreOffice 24.2 and Calibre 7.6 from the example story (Word, EPUB 2/3, curly quotes, real footnotes; the two `.odt` files by LibreOffice 26.2 on Windows, see `TOOLS.txt`) and a features chapter (lists, picture, table, quotation, footnote) and the developer tool that regenerates them (needs all three programs; the tests do not). Regenerating rewrites every file (new IDs and dates); commit only files whose content changed. Read only by `tests/test_real_tools.py`. |
| `tools/gui_selftest.py` | Drives the real window (14 items). `tools/benchmark.py` times and verifies. `tools/make_example.py` writes the whole example (the story text lives there) and derives the problem manuscript's four planted problems in code. |
| `publishing_checker/ai_review.py`, `AI Review.bat` | Optional AI review (1.9.0), advisory only: reads the manuscript with `readers.read_document`, sends it once per check (shared block with `cache_control` first, check instruction after; structured JSON output; server-side `fallbacks` on Opus/Sonnet) and lists findings. Every quote is looked up in the manuscript (`_quote_found`); a missing quote is marked. Spending cap: a request is sent only if spent + its highest possible cost (`request_maximum`) stays within `--max-dollars`. Without `--yes` it asks on a console and refuses otherwise. Saving goes through `save_report` with the manuscript and guide protected. Tests: `tests/test_ai_review.py` (fake client; one test through the real SDK with a mock HTTP transport, skipped without the SDK). |

To recognise a new harmless Word element, add it to `METADATA_REASONS` **with its reason** and to
the set for the position where it occurs (`BLOCK_KNOWN`, `INLINE_KNOWN`, `RUN_KNOWN`,
`GRID_KNOWN`). Never recognise by local name alone; compare full `{namespace}name` tags.

## Status (2026-11-21)

| Version | Where | Notes |
|---|---|---|
| 1.0.0 | PR #1, `main` `fcc278a` | Verified on Windows (Python 3.14.7 / Tk 9.0): 87 and later 110 tests passed with 2 expected skips; real window exercised; launcher fallback to `python` worked. |
| 1.1.0 - 1.3.1 | PRs #2-#4, `main` `54f29f5` | Linux evidence only. |
| 1.3.2 security revision | pushed directly to `main` (`c8eb674`..`c9727b6`, 2026-10-23) | Resource limits, package validation, hardened saving. README records Windows Python 3.14.7: 271 tests, 267 passed, 4 platform skips. |
| 1.4.0 | PR #5 (commit `a1b9fe3`, ZIP SHA-256 `10e0995e...2e0c`) | Superseded candidate, never released. |
| 1.5.0 | PR #5 from branch `claude/brave-wozniak-fl6puf` (ready for review, not merged) | 1.4.0 plus the rewritten example story, the welcome page, the book map, the side-by-side comparison card and a sharper icon. Release candidate, waiting for Windows verification. 2026-11-05: one window fix added (closing during a check left the progress bar's Tcl timer running; it printed "application has been destroyed"), so the candidate commit and its ZIP SHA-256 changed: rebuild the ZIP from the branch tip before Windows verification. 2026-11-06: candidate `66260e4` (BCC notes removed from CLAUDE.md), ZIP SHA-256 `ddf87fcf...7b5ef8`; superseded by 1.6.0. |
| 1.6.0 | PR #5, same branch (`9b46c29`, ZIP SHA-256 `99c55d87...295a`) | 1.5.0 plus native footnote/endnote comparison, a larger diagnostic work cap (`4485bc0`, separate commit), and the comparison card's handling of changed text ending in `]`. Superseded by 1.7.0. |
| 1.7.0 | PR #5, same branch | 1.6.0 plus EPUB checking (`7325158`): the finished e-book checked against the approved chapters, an EPUB edition in the example, a 14th self-test item; a note explaining a contents page in an EPUB's reading order (`2f1b84c`); the window guide's footnote/e-book tips, scrollbar and aligned table (`8ddf5f2`). Candidate `284c1dc`, ZIP SHA-256 `c68e68d5...44a5`; superseded by 1.7.1. |
| 1.7.1 | PR #5, same branch (`feca684`) | 1.7.0 plus files made by real programs (pandoc, LibreOffice, Calibre) as test fixtures, and a display-only label for differences that are only quote marks, apostrophes, dashes or ellipses. Results unchanged. Automated Windows checks passed 2026-11-21 (see "Evidence for 1.7.1 on Windows"); Jason's hand checks not done. Superseded by 1.8.0 as the candidate. |
| **1.8.0** | Same branch, **local commit only** (not pushed; Jason's go-ahead needed) | 1.7.1 plus `.odt` reading (approved chapters or manuscript; notes compare equal with Word's), two LibreOffice-made `.odt` fixtures, a faster heading check on clean books (`compare.py`, results unchanged), the curly-quote rule and the `epub_leave_out` manifest setting. Release candidate, waiting for push approval and Windows hand checks. |
| **1.9.1** | branch `claude/20261224-ai-review-monthly-cap`, on 1.9.0 (`5ea160f`) | The AI review only: no other key is ever used, a monthly cap and usage log shared with shotlist-maker, sync-pitch-kit and draft-stills, and a declined first try counted before sending and after. The check itself is unchanged. Evidence: 466 passed, 7 skipped on Linux; no live API call. |
| **1.9.2** | branch `claude/20261226-paid-check-repairs`, on 1.9.1 (`6116673`) | Ten repairs from a full code check on 2026-12-26, each with a test in `tests/test_paid_check_repairs.py` that fails on 1.9.1. Results can change in three cases: CDATA text in an EPUB is now read, header/footer words a style hides or numbers are now unreadable instead of plain text, and a missing paragraph is placed before the paragraph that follows it. Not run by hand in a real window. |
| **1.9.0** | branch `claude/20261224-one-version` (the AI review from `claude/pc-ai-checks`, moved onto this 1.8.0; the other 1.8.0, `1bad8a8`, is not in it, so Strict Open XML Word files are not read) | 1.8.0 plus the optional AI review (`python -m publishing_checker.ai_review`, `AI Review.bat`). Check results unchanged; the AI review uses Jason's Anthropic API credits and needs `pip install anthropic` and a key in `BACKGROUND_ANTHROPIC_API_KEY` (never `ANTHROPIC_API_KEY`: system-wide, it would make Claude Code bill API credits). Not tried against the live API from here (no key in the build machine). |

No tag or GitHub release exists for 1.1.0 or later: creating releases is refused for this session
type (HTTP 403), and publication must follow Windows verification of the exact candidate anyway.
The release ZIP is built with `git archive` from the candidate commit; its SHA-256 is given in the
pull request and the release notes (it cannot be written into the commit it is built from).

### What PR #5 contains

1. **Unrecognised Word content (1.3.2).** `w:subDoc` is an ERROR ("Linked subdocument") with unlink
   steps; `w:contentPart` is an ERROR (main's decision). Other unrecognised elements, including
   ones without text and from other namespaces, are named with their position and give PASS
   (LIMITED COVERAGE). Foreign `p`/`r`/`t` are never read as Word text; an unknown wrapper is
   reported even around Word paragraphs, whose text stays the "Omitted text" ERROR.
2. **Merge of main's security revision** (conflict only in the feature scan; resolved as above).
3. **Limits that fit real books (`28ad0f7`).** Main's first limits refused an ordinary
   120,000-word formatted manuscript (Word splits edited paragraphs into several formatted runs:
   about 200,000 XML elements) and Word files with a few dozen photos. Now: 1,000,000 XML nodes
   (about 300 bytes and 4 microseconds each), 64 MiB consumed XML, 48 MiB per part, 256 MiB per
   .docx, 1 GiB declared expansion (pictures are counted, never decompressed), 1 GiB per check.
   Depth, text, member, ratio, paragraph and character limits are unchanged. Raising these was a
   judgement call on the owner's security work; it is a separate commit so it can be reviewed or
   reverted on its own.
4. **Window and manifest editor (1.4.0).** See README section 3.
5. **1.5.0.** The example became a real short story ("The Lighthouse Keeper": Mara, Jonah,
   Ellery Vance, the late Tobias) with the same four planted problems and key lines, so its
   results and findings are unchanged; only the quoted paragraph/line numbers moved. The window
   gained a welcome page, the book map (one coloured block per chapter, hover and click), a
   side-by-side comparison card for the selected difference, and an icon drawn at 16-64 px.
6. **1.6.0: footnotes and endnotes (`3e0935f`).** Word files with native notes were an ERROR; now
   each referenced note is compared: `[footnote]` marks its place in the paragraph and its text
   follows as `[footnote text] ...` paragraphs. Note numbers are not compared. Typed imitations
   never match (U+200B wrapping). Broken notes (missing text, bad part, duplicate number, separator
   reference, double reference, note in a note) are ERROR; hidden/tracked/numbered/unrecognised
   content inside notes gets the usual result. A heading may carry a note when sources include
   their heading; otherwise "Heading with a note" explains it and the check cannot pass.
7. **Work cap (`4485bc0`).** `MAX_WORK` 60 million -> 400 million estimated units: the estimate is
   about 100x real work, and a note-heavy book with every note edited fell back to the whole-text
   comparison (first difference only). Measured: 290 million units, 2.5 s, 13 MB. Deadline and
   per-call caps unchanged. Separate commit so it can be reviewed or reverted on its own.

8. **1.7.0: EPUB (`7325158`).** Any input, usually the assembled manuscript, can be an `.epub`
   (see `epub.py` in the code map and README section 7). Everything in the spine counts, so cover,
   copyright, contents and back-matter pages must be in the approved text or are reported as
   added. EPUB notes are ordinary text, so a book whose Word sources use native notes differs from
   its EPUB (a note explains this). `example/assembled_clean.epub` passes.

9. **1.7.1: real-tool files and the quote/dash label.** Word files and EPUBs saved by pandoc 3.1.3,
   LibreOffice 24.2 and Calibre 7.6 from the example story read correctly (PASS; real LibreOffice footnotes
   match pandoc's; an EPUB title page is reported as added front matter). Pandoc's default "smart
   quotes" turned every straight quote curly: 8 correct differences that looked like edits. Now a
   changed paragraph whose words are the same and whose quote/apostrophe/dash/ellipsis characters
   differ says so in the finding, the summary, the chapter overview and the banner. Display only:
   still DIFFERENCES, exit 1. A features chapter (numbered list, bullet, picture, table, block
   quotation, footnote) from both tools gives the expected results (Word: numbering ERROR, picture
   not checked, table and note explained); LibreOffice's EPUB export drops the table header row and
   list numbers, and the check reports the header text as missing. Calibre 7.6's default EPUB
   passes with its generated cover picture named (PASS (LIMITED COVERAGE)); it writes bullets as
   text, numbered lists as lists, and footnotes as plain links. Calibre's EPUB 3 option crashed
   (a Calibre bug), so only its default EPUB 2 output is covered. LibreOffice's own Word markup
   for the risky features (`tests/fixtures/real_tools/libreoffice-word/`): tracked insertion and
   deletion, hidden words, hidden paragraph and text box give ERROR; comment and header give PASS
   (LIMITED COVERAGE); an endnote is compared and passes.

10. **1.8.0: OpenDocument text (`.odt`).** Given an independent adversarial review that looked for
   ways past the reader's rules; the findings that applied were fixed (fields with no stored text, a header
   holding only a field, numbering and hiding through paragraph styles, the default style and
   `style:map` conditions, LibreOffice Math formulas). Accepted, documented limits shared with the
   Word reader: text coloured like the page or covered by a shape, and margin line numbers. Ruby
   text is named (LIMITED COVERAGE), as in EPUBs. LibreOffice's `.txt` import makes one paragraph
   with line breaks, so the problem example converted that way is not a useful fixture.
   Also `compare._near_miss_headings` now skips approved paragraphs before building its keys:
   identical results, and a clean book no longer pays for keys it never uses.

11. **1.8.0: e-book pages left out by name (`epub_leave_out`).** Planned from an outside review's
   rule "exact, unique spine-item identification; never broad patterns": a typo, a name matching
   several pages, the same page named twice, or a left-out page holding approved chapter text is
   ERROR. Left-out pages keep every reader check (hidden text, budgets, DRM) and are named with
   their word count as NOT_CHECKED, so the best result is PASS (LIMITED COVERAGE), per rule 1
   (uncompared content is never a plain PASS). A plain PASS would need Jason's decision. The
   check for chapter text compares whole paragraphs, not headings, so a contents page can be left
   out. The manifest editor keeps the list but does not edit it (Notepad, README section 7).

12. **1.8.0: header and footer wording (`approved_headers_footers`).** Planned with an outside
   design review, cut to its smallest safe part: a manifest list of approved wording, compared per
   paragraph of every Word header/footer part (`readers._header_footer_paragraphs`, all variants,
   even ones `titlePg`/`evenAndOddHeaders` hide) and every shown ODF master-page header/footer
   (`odt._header_footer_paragraphs`). Page-number fields and Word's Heading STYLEREF are left out
   (generated); any other field, picture or text box makes the paragraph NOT_CHECKED (default-deny);
   an unreadable part is ERROR. Differences are added after `consistency_guard`, which compares the
   chapter text only. Without the setting, readers behave exactly as before. An adversarial review
   (Vibe) found three gaps, all fixed with tests: a page-number field whose saved result shows
   words (Word and ODF; now it must look like a number), and an ODF frame anchored to the page
   directly in a header (now named). Its fourth finding (deep span nesting crashing the recursive
   ODF walker) cannot happen: the XML depth limit is 64. Also fixed from self-review: hidden
   formatting and tracked changes in Word headers, and ODF styles that hide or number header
   text, make the paragraph NOT_CHECKED. Not done: per-section expectations (which page shows
   which head); Word STYLEREF results are trusted as the heading Word fills in.

### What `claude/pc-ai-checks` adds (1.9.0)

14. **Optional AI review** (`ai_review.py`): checks `consistency`, `claims`, `voice` (needs
    `--guide`) and `notes`; options `--model`, `--effort`, `--max-dollars` (default 5, at most 100),
    `--dry-run`, `--yes`, `--save-report`, `--overwrite-report`. Exit 0 done, 1 partial (a check
    skipped by the cap, declined or cut short), 2 error. Output is labelled advisory; model text
    goes through `safe_text`. `AI Review.bat` asks for paths and the cap and never passes `--yes`.
    Prices and model names are in `PRICES` at the top of the module; update them when the API's
    prices change. Fallback answers are priced at the fallback rate (`FALLBACK_PRICE`).

## Commands (repository folder)

```
python3 -B -W error::ResourceWarning -m unittest discover -s tests -t .   # full suite
xvfb-run -a python3 -B tools/gui_selftest.py                              # real window (Linux, virtual display)
python3 -B tools/benchmark.py                                             # timing + correctness
python3 -B -m publishing_checker example/manifest.json example/assembled_clean.docx           # PASS, exit 0
python3 -B -m publishing_checker example/manifest.json example/assembled_clean.epub           # PASS, exit 0
python3 -B -m publishing_checker example/manifest.json example/assembled_with_problems.txt    # DIFFERENCES (4), exit 1
python3 -B -m publishing_checker.ai_review example/assembled_clean.docx --dry-run            # AI review plan, sends nothing
```

Build machine notes (containers are replaced between sessions; reinstall as needed): Tk 8.6.14 for
`/usr/bin/python3.12` comes from apt (`apt-get update && apt-get install -y python3-tk`, plus
`xvfb`); Python 3.10 and 3.14 with Tk 9.0.3 come from uv (`~/.local/bin/uv python install 3.10 3.14`,
then `uv python find 3.14`). Start the virtual display with `xvfb-run -a` in the same command as the
test. Screenshots for visual review: `import -window root -crop WxH+X+Y out.png` (ImageMagick)
inside the same `xvfb-run`; run such scratch scripts with `-B` so no `__pycache__` is left. On
Windows: `py -3 -B -m unittest discover -s tests -t .` and `py -3 -B tools\gui_selftest.py`.

## Evidence for 1.9.0 (Linux only)

Measured 2026-12-11 on Linux (shared cloud machine):

- Full suite, 478 tests (22 new in `tests/test_ai_review.py`), `-W error::ResourceWarning`: OK on
  Python 3.10.20, 3.11, 3.12, 3.13 and 3.14.6; 7-10 skips. The real-SDK tests ran on 3.13
  (anthropic 2.20.0 with httpx2 and a mock transport; no network) and is skipped elsewhere.
- Real-window self-test 15/15 on Tk 8.6 and Tk 9.0; examples PASS/PASS/PASS/DIFFERENCES;
  benchmark nine scenarios CORRECT. The AI review was not run against the live API.

## Evidence for 1.8.0 (Windows, automated only)

Measured 2026-11-21 on Windows 11 (10.0.26200), a busy shared PC, in the working tree of the
local 1.8.0 commit:

- Full suite, 404 tests, `-W error::ResourceWarning`: OK (4 skips: missing-Tkinter, two POSIX
  permission tests, symbolic links without Developer Mode) on Python 3.15.2, 3.14 and 3.12.16.
- Real-window self-test: 14 passed, 0 failed (Python 3.15.2, Tk 9.0.4).
- Examples: clean `.docx` and `.epub` PASS (exit 0); problem file DIFFERENCES with 4 findings
  (exit 1); `example/` unchanged.
- Benchmark: all 7 scenarios CORRECT. Times are not comparable with Linux: the PC was short of
  memory and the same check varied between 1 and 40 s from run to run.
- `.odt` files made by LibreOffice 26.2.5.2 from the example story, pandoc's Word file and the
  footnote book: PASS (footnotes compare equal with the Word chapter files).
- The `.odt` tests fail when each safety feature is switched off one at a time (backstop, style
  hiding, text boxes, heading numbering, tracked changes, conditional styles, formulas); checked
  with a throwaway script, not kept in the repository.
- `test_closing_during_a_check` failed twice on the busy PC (Windows cannot delete a file the
  still-running check had open; the test slept a fixed 0.8 s). It now waits for the check thread
  to end; test-only change, 5/5 passes afterwards.
- Curly-quote rule (later commit, same day): 409 tests OK (4 skips) on Python 3.15.2; examples
  unchanged. The new tests fail when the flag never fires and when it fires for any quote change.
- `epub_leave_out` (later commit, same day; the PC was busy, so only focused suites ran): the 10
  new tests in `tests/test_epub_leave_out.py` plus `test_epub`, `test_manifest_builder` and
  `test_inputs`, 64 tests OK on Python 3.15.2. Seven safety rules switched off one at a time in a
  throwaway copy (chapter-text guard, unknown name, NOT_CHECKED note, same page twice, hidden text
  in a left-out page, ambiguous name, duplicate entry): the new tests caught all seven. Then, on
  `6527b4e` (2026-11-22): full suite 419 tests OK (4 skips) on Python 3.15.2 and 3.12.16. Not run
  for it: Python 3.14, the self-test (opens real windows), the benchmark; ZIP not rebuilt.
- Self-test on `c30c8f5` (2026-12-04): 14 passed, 0 failed (Python 3.15.2, Tk 9.0.4).
- `approved_headers_footers` (2026-12-05): 15 new tests in `tests/test_headers_footers.py`; with
  the Word, LibreOffice, manifest, input and PASS-audit suites, 132 tests OK on Python 3.15.2.
  Thirteen rules switched off one at a time in a throwaway copy: twelve caught; the thirteenth
  (skipping Word tab-stop definitions) could never change a result, so that code was removed. Full
  suite: 434 tests OK (4 skips) on Python 3.15.2 for `354ca88`. Review fixes (next commit): 6
  more rules switched off one at a time, all caught; full suite 438 tests OK (4 skips) on Python
  3.15.2 and 3.14.7 for `dce2255`. Not run for it: 3.12, the self-test, the benchmark; ZIP not rebuilt.
- Not run: the hand checks in `WINDOWS-CHECKLIST.md`, Linux, Tk 8.6.

## Evidence for 1.7.1 on Windows (automated only)

2026-11-21, same PC: a ZIP rebuilt from `feca684` with `git archive` (Git 2.56) has the original's
size (476,330 bytes) but SHA-256 `fbdc91ea...2459`, not `a53a4e35...bb74`; all 98 unpacked files
equal the commit (the two `.bat` files after their intended CRLF conversion), so only the ZIP
packing differs. From that unpacked ZIP: 388 tests OK (4 skips) on Python 3.15.2, 3.14 and
3.12.16; self-test 14/14; examples as expected; benchmark 7/7 CORRECT.

## Evidence for 1.7.1 (Linux only)

Measured 2026-11-15 on Linux 6.18 (shared cloud machine):

- Full suite, 388 tests, `-W error::ResourceWarning`: OK on Python 3.10.20 (Tk 9.0), 3.11.18,
  3.12.3 (Tk 8.6), 3.13.18 and 3.14.6 (Tk 9.0); 7-8 skips as before. 19 tests are new: 8 in
  `tests/test_typography.py`, 11 in `tests/test_real_tools.py`. Making `style_only` always false,
  or true for any change, makes them fail.
- Real-window self-test: 14/14 on Tk 8.6 and Tk 9.0. Screenshot of the banner with the curly-quote
  file checked: fits on one line.
- Examples: clean `.docx` and `.epub` PASS; problems DIFFERENCES (exit 1), D2 (em dash to hyphen in
  the protected chapter) now labelled quotes/dashes only. `tools/make_example.py` rewrote
  `example/` byte for byte.
- Benchmark: all seven scenarios CORRECT, same times as 1.7.0.
- Not seen: Windows, files saved by Microsoft Word, EPUBs from Vellum/Atticus.

## Evidence for 1.7.0 (Linux only)

Measured 2026-11-08 on Linux 6.18 (shared cloud machine, 4 CPUs):

- Full suite, 369 tests, `-W error::ResourceWarning`: OK on Python 3.10.20 (Tk 9.0.3), 3.11.18,
  3.12.3 (Tk 8.6.14), 3.13.18 and 3.14.6 (Tk 9.0.3); the usual 7-8 skips. 25 tests are new (24 in
  `tests/test_epub.py`, including EPUB 2 markup from common tools and a contents page in the
  reading order, and one for the example EPUB). Disabling the hidden-text, DRM, style-sheet
  and spine checks one at a time makes their tests fail.
- Real-window self-test: 14/14 on Tk 8.6.14 and Tk 9.0.3 (the new item checks an EPUB through the
  window and a changed Word footnote in the comparison card).
- Examples: `assembled_clean.docx` and `assembled_clean.epub` PASS; problems give DIFFERENCES
  (exit 1). Regenerating the example rewrote the other files byte for byte.
- Benchmark: all seven scenarios CORRECT; the 120,000-word book as EPUB checked in about 0.1 s
  clean and 0.5 s with every paragraph edited (all 1,200 listed).
- Not seen: EPUBs made by real tools (fixtures are hand-built EPUB 3 packages), and Windows.

## Evidence for 1.6.0 (Linux only)

Measured 2026-11-06 on Linux 6.18 (shared cloud machine, 4 CPUs):

- Full suite, 344 tests, `-W error::ResourceWarning`: OK on Python 3.10.20 (Tk 9.0.3), 3.11.18,
  3.12.3 (Tk 8.6.14), 3.13.18 and 3.14.6 (Tk 9.0.3). Skips: the 7 Windows-only tests, plus the
  missing-Tkinter test where Tk exists. 29 tests are new: 28 in `tests/test_notes.py`, plus one
  for the comparison card's highlight parser.
- Real-window self-test: 13/13 on Tk 8.6.14 and Tk 9.0.3.
- Examples unchanged: clean gives PASS (exit 0); problems give DIFFERENCES with 4 findings (exit 1).
- Benchmark: all five scenarios CORRECT, including a clean 120,000-word book with 400 footnotes
  (PASS, about 0.2 s) and every footnote edited (400 changed passages, about 0.2 s).
- Before the work-cap commit, a 160,000-word book with 800 footnotes, every one edited, fell back
  to the whole-text comparison; with it, all 800 were listed (2.5 s, 13 MB).
- Not seen: footnotes made by real Microsoft Word (fixtures imitate Word's markup: separator
  entries, `FootnoteReference` runs, `footnoteRef` marks). Checklist section 11c covers it.

## Evidence for 1.5.0 (Linux only)

Measured 2026-10-31/11-01 on Linux 6.18 (shared cloud machine, 4 CPUs):

- Full suite, 315 tests, `-W error::ResourceWarning`: OK on Python 3.10.20 (Tk 9.0.3), 3.11.18,
  3.12.3 (Tk 8.6.14), 3.13.18 and 3.14.6 (Tk 9.0.3). Skips: 7 Windows-only security tests
  everywhere, plus the missing-Tkinter test where Tkinter is installed.
- Real-window self-test: 13/13 on Tk 8.6.14 (Python 3.12.3) and Tk 9.0.3 (Python 3.14.6 and
  3.10.20); longest pause during a 3-second check 22-25 ms. The colour-mark item checks exact
  positions after an emoji on both Tk generations, and the comparison card's highlighted words.
- Examples: clean gives PASS (exit 0); problems give DIFFERENCES with findings D1-D4 (exit 1).
  `example/` unchanged.
- Benchmark: all scenarios CORRECT; 1.3.1 and 1.4.0 back to back took the same time (clean book
  0.11-0.17 s, fully edited 0.59-0.73 s).
- Limits: the three regression tests in `tests/test_real_book_sizes.py` fail on the old limits. A
  250,000-word formatted manuscript (8 runs per paragraph, 556,000 elements, 19.5 MiB XML) passed
  in 3.1 s with about 310 MB peak memory.
- Earlier evidence for the 1.3.2 reader change still holds: the 12 tests in
  `tests/test_unrecognized_content.py` gave 22 failures in 8 methods on 1.3.1.
- Visual review: screenshots of the window (welcome page, PASS, DIFFERENCES, book map hover, jump
  with comparison card, find), the icon at each size and the manifest editor were inspected under
  Xvfb with the `clam` theme; `docs/window.png` is one of them. Windows uses
  its native `vista` theme, which was not seen.

Re-checked 2026-11-05 after the close fix (same Linux machine type): full suite OK on Python
3.11, 3.12.3 (Tk 8.6.14), 3.13.16 and 3.14.6 (Tk 9.0); real-window self-test 13/13 on Tk 8.6.14 and
Tk 9.0 with no Tcl error printed; both examples and the benchmark correct. The new assertion in
`test_closing_during_a_check` fails without the fix.

**Limitations:** no `.docx` saved by real Microsoft Word exists on the build machine (fixtures
imitate Word's markup); the Windows look, DPI scaling, native dialogs and clipboard were not
seen. `WINDOWS-CHECKLIST.md` covers them.

## Remaining checks before publication (Windows, by Jason)

All of `WINDOWS-CHECKLIST.md` on the exact candidate ZIP (SHA-256 compared first): launchers and the
inside-the-ZIP message; the test suite (438 tests, 3-5 explained skips); the real-window self-test
(14 items); the example EPUB (checklist 4b.7); a real Word file with a footnote (checklist 11c); the window's look on Windows (sharp text and icon, fits the screen, welcome page,
banner colours, book map); native Open/Save dialogs; navigator, colour marks, the side-by-side
card, find, Copy report, text size, Help menu; save, cancel,
both replace questions and refusal to overwrite an input; inputs changed after a check, during the
save dialog and by choosing another file; closing during a check; spaces/Unicode folder names;
long paths (complete PASS or clear ERROR); OneDrive online-only files (checklist section 10:
"not applicable", Jason does not use OneDrive); a file saved by real Word (expect plain
PASS; record any "does not recognise" note); a real master document (expect ERROR); `.odt` files
saved by LibreOffice (checklist 11d: plain PASS, one changed word found, footnote book PASS); the manifest
editor (add, order, headings, protected, problems, refusal over a chapter file, the headings
question, save, edit, cancel). Then: merge, tag and release only with Jason's approval and the
platform's permissions.

## Later (not in 1.8.0)

- Other formats: `.doc`, `.rtf`, `.pdf`, flat `.fodt`, Strict Open XML `.docx`.
- EPUB: matching EPUB note links with Word native notes; EPUBs from pandoc, LibreOffice
  and Calibre have been tried (1.7.1), but not from Vellum, Atticus or Word.
- (Decided 2026-11-21, Jason: "Curly quotes." Quote styles are never made equal; straight marks
  where the approved text is curly are flagged as a typography mismatch. Not an open question.)
- Header and footer placement (which page shows which header); the wording is compared since the
  `approved_headers_footers` setting (1.8.0). Also checking `PAGE` field results for stray words.
- Remembering recent files would need a settings file; not done, because the program writes
  nothing unasked. Drag-and-drop needs a non-standard Tk extension.
- Anything the Windows verification of 1.7.1 finds (for example unrecognised elements in files
  saved by real Word).

## Working rules for AI sessions

- Develop on the designated branch; push only there. Open a PR when asked; merge only with explicit
  authorization and within repository gates. Never create a tag or release before Windows
  verification of the exact candidate.
- `main` can move without this branch (the owner pushed the security revision directly). Fetch it
  before work and merge it into the PR branch when it has moved.
- Commit messages end with the session's attribution lines; never put model names in the repository.
- Before claiming a result, run the suite on every available Python, the self-test on both Tk
  generations, both examples and the benchmark; report skips and what could not be run.
