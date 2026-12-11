# CLAUDE.md: Publishing Checker project notes

Read this before changing anything. It records the scope, the current status, how to verify a
change, and what is still open. Keep it current: update it in the same change as the code.

## What this is

An offline checker for one nontechnical Windows user (Jason). It compares the approved chapter
files listed in a JSON manifest (`.txt`, `.docx` or `.odt`) with an assembled manuscript (those, or `.epub`), and reports
`RESULT: PASS`, `RESULT: PASS (LIMITED COVERAGE)`, `RESULT: DIFFERENCES` or `RESULT: ERROR`
(exit 0 / 0 / 1 / 2). It has a command line, a Tkinter window with a manifest editor, two Windows
`.bat` launchers, an artificial example, tests and tools. The user-facing documentation is
`README.md`; Windows verification steps are in `WINDOWS-CHECKLIST.md`.

## Rules that do not change

- The check itself: Python standard library only. No network access at runtime, no AI service, no
  installer. The optional AI review (1.9.0, `ai_review.py`, asked for by Jason on 2026-12-10 so his
  monthly API credits get used) is a separate command: no checker module imports it, it never
  changes a check result, it needs the `anthropic` package only for a real run, and its tests mock
  the API. Never let the check depend on it.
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
| `publishing_checker/odt.py` | OpenDocument text reader (1.8.0), built to the same rules as the Word reader: package checks (mimetype, manifest, password-protected files, templates and master documents refused), `_Styles` (parent chain, hidden text, list styles meaning numbering, symbol fonts, default styles), and `_Extractor`, which consumes every text node it reads and records excluded subtrees, so `_omitted` can report unread text as "Omitted text". Every element is read, skipped with a reason (`METADATA`), reported (ERROR or NOT_CHECKED) or named as unrecognised. Native notes use `notes.reference`/`notes.prefix` exactly like Word, so `.odt` and `.docx` with notes compare equal. Uses the shared `XMLBudget`/`LimitedTree` (no DTDs, depth/node/byte caps). |
| `publishing_checker/notes.py` | How native footnotes/endnotes appear in compared text (1.6.0): `reference()` marks a note's place, `prefix()` starts its text paragraphs, both wrapped in U+200B (which `normalize` removes from all input, so typed text cannot imitate a note); `display()` shows them as plain brackets (used by `safe_text` and `_show`); `plain()` recognises a heading that carries a note. |
| `publishing_checker/epub.py` | EPUB reader (1.7.0): mimetype, DRM (`encryption.xml`, font obfuscation allowed), container, package, spine of the default rendition; each XHTML document tokenized by `html.parser` (no DTD/entities) into paragraphs (`BLOCK` ends one, `INLINE` is read, `SKIP` is not text), charged to the shared `XMLBudget`. ERROR: invalid package, DRM, bad spine, encoding, MathML, hidden text (attribute or inline style). NOT_CHECKED: media/SVG, risky CSS (`CSS_RISK`), lists, `q`, ruby, unknown elements, `linear="no"` documents, extra renditions. |
| `publishing_checker/normalize.py` | The documented text normalization (README section 5). |
| `publishing_checker/typography.py` | Display only (1.7.1): `style_only()` says whether a changed paragraph differs only in quote marks, apostrophes, dashes or ellipses; `compare.py` sets `Finding.style_only`, and the report, overview, banner and navigator name it (the navigator reads only the finding's message, never the quoted text). Never makes texts equal. |
| `publishing_checker/manifest.py` | Manifest parsing and validation. `epub_skip_documents` (1.8.0): optional list of EPUB documents to leave out; `epub._skip_matches` requires each name to match exactly one spine document (member path, path relative to the package, or file name), and every left-out document is a NOT_CHECKED note, so the best result is PASS (LIMITED COVERAGE). |
| `publishing_checker/findings.py` | Finding records and severities (ERROR, DIFFERENCE, NOTE). A NOTE of kind `NOT_CHECKED` ("Not checked", defined in `readers.py`) turns a PASS into PASS (LIMITED COVERAGE). |
| `publishing_checker/compare.py`, `work_budget.py` | Paragraph alignment (exact DP up to 250,000 cells, banded beyond) and change descriptions, under a bounded diagnostic work budget. Similarity only chooses what to show; it never decides PASS. |
| `publishing_checker/check.py` | Orchestration, statuses, exit codes, input fingerprints (`InputRecord`, `changed_inputs`), the final whole-text guard. |
| `publishing_checker/report.py`, `presentation.py` | Report text (headline, INPUTS CHECKED, overview, findings, last line); control and direction-formatting characters are shown as visible escapes (display only). |
| `publishing_checker/saving.py`, `safe_directory.py`, `windows_directory.py` | Safe saving: private destination folders, pinned directory handles, atomic publication, inputs re-verified before writing and before publication. `save_report(..., extension=".json")` saves manifests from the editor with the same protections. |
| `publishing_checker/limits.py`, `docx_limits.py`, `opc.py` | Resource limits (file sizes, characters, paragraphs, ZIP and XML budgets) and strict Word package validation. Since 1.8.0 `LimitedTree` also translates the Strict Open XML names listed in `STRICT_NAMESPACES` (and Strict relationship types) to the Transitional ones while parsing and sets `budget.strict`; any other `purl.oclc.org` namespace is left alone and so reported as unrecognised. An exceeded limit is ERROR, never PASS, and names the file. |
| `publishing_checker/cli.py` | Command line. |
| `publishing_checker/gui.py` | The window: worker thread + queue polled with `root.after`; timers cancelled on close; 2-second input watcher; saving re-checks SHA-256. Welcome page, banner, book map, navigator, colour marks, side-by-side comparison card, find, Copy report, text size, menu, shortcuts, DPI awareness on Windows, an icon drawn at 16-64 px. Test hooks: the first three `StringVar`s are manifest, manuscript, status; buttons "Run check" and "Save report..." get their commands through `configure`; exactly one `insert` per `show`. |
| `publishing_checker/report_view.py` | Pure functions: navigator outline, colour marks, banner text, book-map layout (`book_map_layout`, `block_at`) and comparison excerpts (`excerpts`, `segments`) from a result/report; `tk_index` converts columns for Tk 8.6 (characters above U+FFFF count twice) and Tk 9. |
| `publishing_checker/manifest_builder.py`, `manifest_editor.py` | Manifest editor logic (draft, validation in plain words, relative paths, heading suggestions) and its window. |
| `tests/fixtures/real_tools/`, `tools/make_real_tool_fixtures.py` | Files made by pandoc 3.1.3, LibreOffice 24.2 and Calibre 7.6 from the example story (Word, EPUB 2/3, curly quotes, real footnotes) and a features chapter (lists, picture, table, quotation, footnote) and the developer tool that regenerates them (needs all three programs; the tests do not). Regenerating rewrites every file (new IDs and dates); commit only files whose content changed. Read only by `tests/test_real_tools.py`. |
| `tests/odt_builder.py` | Builds artificial `.odt` files for tests, the example and the benchmark. `tests/docx_builder.to_strict()` turns a `.docx` into a Strict one (no free tool here writes Strict). |
| `publishing_checker/ai_review.py`, `AI Review.bat` | Optional AI review (1.9.0), advisory only: reads the manuscript with `readers.read_document`, sends it once per check (shared block with `cache_control` first, check instruction after; structured JSON output; server-side `fallbacks` on Opus/Sonnet) and lists findings. Every quote is looked up in the manuscript (`_quote_found`); a missing quote is marked. Spending cap: a request is sent only if spent + its highest possible cost (`request_maximum`) stays within `--max-dollars`. Without `--yes` it asks on a console and refuses otherwise. Saving goes through `save_report` with the manuscript and guide protected. Tests: `tests/test_ai_review.py` (fake client; one test through the real SDK with a mock HTTP transport, skipped without the SDK). |
| `tools/gui_selftest.py` | Drives the real window (15 items). `tools/benchmark.py` times and verifies. `tools/make_example.py` writes the whole example (the story text lives there) and derives the problem manuscript's four planted problems in code. |

To recognise a new harmless Word element, add it to `METADATA_REASONS` **with its reason** and to
the set for the position where it occurs (`BLOCK_KNOWN`, `INLINE_KNOWN`, `RUN_KNOWN`,
`GRID_KNOWN`). Never recognise by local name alone; compare full `{namespace}name` tags.

## Status (2026-12-05)

| Version | Where | Notes |
|---|---|---|
| 1.0.0 | PR #1, `main` `fcc278a` | Verified on Windows (Python 3.14.7 / Tk 9.0): 87 and later 110 tests passed with 2 expected skips; real window exercised; launcher fallback to `python` worked. |
| 1.1.0 - 1.3.1 | PRs #2-#4, `main` `54f29f5` | Linux evidence only. |
| 1.3.2 security revision | pushed directly to `main` (`c8eb674`..`c9727b6`, 2026-10-23) | Resource limits, package validation, hardened saving. README records Windows Python 3.14.7: 271 tests, 267 passed, 4 platform skips. |
| 1.4.0 | PR #5 (commit `a1b9fe3`, ZIP SHA-256 `10e0995e...2e0c`) | Superseded candidate, never released. |
| 1.5.0 | PR #5 from branch `claude/brave-wozniak-fl6puf` (ready for review, not merged) | 1.4.0 plus the rewritten example story, the welcome page, the book map, the side-by-side comparison card and a sharper icon. Release candidate, waiting for Windows verification. 2026-11-05: one window fix added (closing during a check left the progress bar's Tcl timer running; it printed "application has been destroyed"), so the candidate commit and its ZIP SHA-256 changed: rebuild the ZIP from the branch tip before Windows verification. 2026-11-06: candidate `66260e4` (BCC notes removed from CLAUDE.md), ZIP SHA-256 `ddf87fcf...7b5ef8`; superseded by 1.6.0. |
| 1.6.0 | PR #5, same branch (`9b46c29`, ZIP SHA-256 `99c55d87...295a`) | 1.5.0 plus native footnote/endnote comparison, a larger diagnostic work cap (`4485bc0`, separate commit), and the comparison card's handling of changed text ending in `]`. Superseded by 1.7.0. |
| 1.7.0 | PR #5, same branch | 1.6.0 plus EPUB checking (`7325158`): the finished e-book checked against the approved chapters, an EPUB edition in the example, a 14th self-test item; a note explaining a contents page in an EPUB's reading order (`2f1b84c`); the window guide's footnote/e-book tips, scrollbar and aligned table (`8ddf5f2`). Candidate `284c1dc`, ZIP SHA-256 `c68e68d5...44a5`; superseded by 1.7.1. |
| 1.7.1 | PR #5, same branch (ready for review, not merged) | 1.7.0 plus files made by real programs (pandoc, LibreOffice) as test fixtures, and a display-only label for differences that are only quote marks, apostrophes, dashes or ellipses. Results unchanged. Candidate `feca684`; superseded by 1.8.0 if Jason takes it. |
| **1.8.0** | branch `claude/publishing-checker-dec5` (made from PR #5's tip `feca684`; no PR yet, not merged) | 1.7.1 plus three items from the "Later" list: `.odt` files (chapters or manuscript), Strict Open XML `.docx`, and the manifest setting `epub_skip_documents` with its editor field. Results for files and manifests that worked before are unchanged. Release candidate, waiting for Jason's choice of branch and Windows verification. |
| **1.9.0** | branch `claude/pc-ai-checks` (made from 1.8.0's tip `1bad8a8`; no PR yet, not merged) | 1.8.0 plus the optional AI review (`python -m publishing_checker.ai_review`, `AI Review.bat`). Check results unchanged; the AI review uses Jason's Anthropic API credits and needs `pip install anthropic` and a key in `BACKGROUND_ANTHROPIC_API_KEY` (never `ANTHROPIC_API_KEY`: system-wide, it would make Claude Code bill API credits). Not tried against the live API from here (no key in the build machine). |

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

9. **1.7.1: real-tool files and the quote/dash label.** Word files and EPUBs saved by pandoc 3.1.3
   and LibreOffice 24.2 from the example story read correctly (PASS; real LibreOffice footnotes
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

### What `claude/publishing-checker-dec5` adds (1.8.0)

10. **OpenDocument (`odt.py`).** `.odt` reads like `.docx`: paragraphs/headings, spans, links,
    `text:s`/tab/line break, fields as last saved (NOTE), indexes read as text (NOTE), tables
    (NOTE), ruby (NOTE), native footnotes/endnotes (compared, same markers as Word). ERROR:
    tracked changes, hidden text (style chain, `text:display`, hidden paragraphs/sections and
    conditions), text frames/shapes with text, equations, automatic numbering (list items and
    outline numbering with a format, prefix, suffix or bullet), linked sections/master documents,
    broken notes, encrypted packages, templates/master MIME types, unread text. NOT_CHECKED:
    pictures/objects, headers/footers with typed text, comments, form controls, symbol fonts,
    unrecognised elements. Real LibreOffice 24.2 `.odt` fixtures match its Word fixtures exactly.
11. **Strict Open XML.** Read by name translation in `LimitedTree` (see the code map), not by a
    second reader, so every Word rule applies unchanged; a NOTE says the file is Strict. An
    element and its Strict twin on one tag (duplicate attribute after translation) is refused.
    Every real-tool Word fixture translated to Strict reads exactly like the original.
12. **`epub_skip_documents`.** Leaves named EPUB spine documents out. Never a full PASS; unknown,
    ambiguous or doubly named pages stop the check (ERROR); a NOTE when the manuscript is not an
    EPUB. The manifest editor has a field "E-book pages to leave out" (comma separated). A manifest
    using it is refused by 1.7.1 and earlier (unknown setting), which is the safe direction.
13. `example/assembled_clean.odt` (from `tools/make_example.py`; the other example files are byte
    for byte unchanged), a 15th self-test item, two OpenDocument benchmark scenarios, and the DTD
    message no longer says "DOCX" (it is shared by `.docx`, `.odt` and `.epub`).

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
python3 -B -m publishing_checker example/manifest.json example/assembled_clean.odt            # PASS, exit 0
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

## Evidence for 1.8.0 (Linux only)

Measured 2026-12-05 on Linux 6.18 (shared cloud machine):

- Full suite, 456 tests, `-W error::ResourceWarning`: OK on Python 3.10.20 (Tk 9.0), 3.12.3
  (Tk 8.6), 3.13.18 and 3.14.6 (Tk 9.0); 7-8 skips as before (3.11 was not installed this time).
  68 tests are new: 42 in `tests/test_odt.py`, 21 in `tests/test_strict_and_skip.py`, 4 in
  `tests/test_real_tools.py` (LibreOffice `.odt`), 1 for the example `.odt`; two older tests
  changed because their old answer was the refusal (Strict) or the old format list.
- Real-window self-test: 15/15 on Tk 8.6.14 and Tk 9.0.
- Examples: clean `.docx`, `.epub` and `.odt` PASS; problems DIFFERENCES (exit 1).
  `tools/make_example.py` rewrote the other example files byte for byte and the new `.odt`
  identically on a second run.
- Benchmark: all nine scenarios CORRECT; the 120,000-word book as `.odt` about 0.15 s clean and
  0.7 s with all 1,200 paragraphs edited.
- Real files: LibreOffice 24.2 `.odt` (story, story with footnotes, features chapter, the eight
  risky features). Not seen: `.odt` from Word or Google Docs, a Strict file saved by real Word,
  Windows.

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
inside-the-ZIP message; the test suite (456 tests, 3-5 explained skips); the real-window self-test
(15 items); the example EPUB and `.odt` (checklist 4b.7, 4b.7a); a Strict file saved by real Word, an
`.odt` from LibreOffice/Word and a left-out e-book page (checklist 11d); a real Word file with a footnote (checklist 11c); the window's look on Windows (sharp text and icon, fits the screen, welcome page,
banner colours, book map); native Open/Save dialogs; navigator, colour marks, the side-by-side
card, find, Copy report, text size, Help menu; save, cancel,
both replace questions and refusal to overwrite an input; inputs changed after a check, during the
save dialog and by choosing another file; closing during a check; spaces/Unicode folder names;
long paths (complete PASS or clear ERROR); OneDrive online-only files online and offline (complete
reading or clear ERROR, never a silent incomplete PASS); a file saved by real Word (expect plain
PASS; record any "does not recognise" note); a real master document (expect ERROR); the manifest
editor (add, order, headings, protected, problems, refusal over a chapter file, the headings
question, save, edit, cancel). Then: merge, tag and release only with Jason's approval and the
platform's permissions.

## Later (not in 1.8.0)

- Other formats: `.doc` and `.pdf` cannot be read reliably with the standard library (binary
  Word; PDF text order); `.rtf` and flat `.fodt` could be, if Jason needs them. Done in 1.8.0:
  `.odt`, Strict Open XML `.docx`.
- EPUB: matching EPUB note links with Word native notes (needs a rule for which link is a note
  and where its text goes; a wrong rule could hide a difference, so it needs care and Jason's
  real e-books); EPUBs from pandoc, LibreOffice and Calibre have been tried (1.7.1), but not from
  Vellum, Atticus or Word. Done in 1.8.0: leaving out non-chapter pages (`epub_skip_documents`).
- An explicit, manifest-level choice to treat quote/dash style as equal. Not done: it would let
  a different text PASS, so it needs Jason's decision; 1.7.1 only labels such differences.
- Header and footer text comparison (now named as not checked).
- Remembering recent files would need a settings file; not done, because the program writes
  nothing unasked. Drag-and-drop needs a non-standard Tk extension.
- Anything the Windows verification of 1.8.0 finds (for example unrecognised elements in files
  saved by real Word).

## Working with ChatGPT (shared log)

Jason also works on this program with ChatGPT in the conversation **"Publishing Checker - Work"**
(his ChatGPT "Video Games" project), which reads this repository on GitHub. `GPT-CLAUDE-LOG.md`
is the shared log: each AI adds a dated entry saying what it built or changed, on which branch and
commit, and what it asks the other to do. `AGENTS.md` points other AI tools here. Before editing,
fetch every branch, read the log and look for commits you did not make; never overwrite or revert
another AI's work without Jason's word. This file stays the source of truth for rules and status.

## Working rules for AI sessions

- Develop on the designated branch; push only there. Open a PR when asked; merge only with explicit
  authorization and within repository gates. Never create a tag or release before Windows
  verification of the exact candidate.
- `main` can move without this branch (the owner pushed the security revision directly). Fetch it
  before work and merge it into the PR branch when it has moved.
- Commit messages end with the session's attribution lines; never put model names in the repository.
- Before claiming a result, run the suite on every available Python, the self-test on both Tk
  generations, both examples and the benchmark; report skips and what could not be run.
