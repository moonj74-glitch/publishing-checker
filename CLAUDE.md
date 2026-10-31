# CLAUDE.md: Publishing Checker project notes

Read this before changing anything. It records the scope, the current status, how to verify a
change, and what is still open. Keep it current: update it in the same change as the code.

## What this is

An offline checker for one nontechnical Windows user (Jason). It compares the approved chapter
files listed in a JSON manifest (`.txt` / `.docx`) with an assembled manuscript, and reports
`RESULT: PASS`, `RESULT: PASS (LIMITED COVERAGE)`, `RESULT: DIFFERENCES` or `RESULT: ERROR`
(exit 0 / 0 / 1 / 2). It has a command line, a Tkinter window, two Windows `.bat` launchers, an
artificial example, tests and tools. The user-facing documentation is `README.md`; Windows
verification steps are in `WINDOWS-CHECKLIST.md`.

## Rules that do not change

- Python standard library only. No network access at runtime, no AI service, no installer.
- Inputs are only read, never edited, renamed or moved. A report is written only on request, never
  over an input (checked through links and alternative spellings), atomically when replacing.
- Never a false PASS. Anything that cannot be read completely is an ERROR. Detected content that is
  not compared makes the PASS "LIMITED COVERAGE" and is named in the report. Every route to PASS
  goes through the final whole-text comparison (`consistency_guard`) and the input fingerprints.
- Compatibility: `manifest_version` stays 1; exit statuses 0/1/2 and the four `RESULT:` last lines
  stay as they are. Exit 0 means **either** kind of PASS; a caller that needs full coverage must
  require the last line to be exactly `RESULT: PASS`. Document any result change in README
  section 6 ("Changed in ...").
- Tests and tools use artificial files in temporary folders only. Never use real manuscripts or
  personal files, and never write into `example/` except through `tools/make_example.py`.
- Out of scope unless explicitly requested: formatting/layout checks, an installer or website,
  launcher redesigns, and features beyond the current request.

## Code map

| File | Role |
|---|---|
| `publishing_checker/readers.py` | Reads `.txt` and `.docx`. The DOCX reader is namespace-aware: every element of the main text is read, skipped with a reason (`METADATA_REASONS`), reported by the feature scan (`REPORTED_REASONS`: ERROR or NOT_CHECKED), or recorded as unrecognised (`_DocxExtractor.unrecognised`, which gives a named NOT_CHECKED). A `w:t` that was not consumed is the "Omitted text" ERROR. |
| `publishing_checker/normalize.py` | The documented text normalization (README section 5). |
| `publishing_checker/manifest.py` | Manifest parsing and validation. |
| `publishing_checker/findings.py` | Finding records and severities (ERROR, DIFFERENCE, NOTE). A NOTE of kind `NOT_CHECKED` ("Not checked", defined in `readers.py`) turns a PASS into PASS (LIMITED COVERAGE). |
| `publishing_checker/compare.py` | Paragraph alignment (exact DP up to 250,000 cells, banded beyond) and change descriptions. Similarity only chooses what to show; it never decides PASS. |
| `publishing_checker/check.py` | Orchestration, statuses, exit codes, input fingerprints (`InputRecord`, `changed_inputs`), the final whole-text guard. |
| `publishing_checker/report.py` | Report text (headline, INPUTS CHECKED, overview, findings, last line). |
| `publishing_checker/saving.py`, `safe_directory.py`, `windows_directory.py` | Safe saving: private destination folders, pinned directory handles, atomic publication, inputs re-verified before writing and before publication. |
| `publishing_checker/limits.py`, `docx_limits.py`, `work_budget.py`, `opc.py` | Resource limits (file sizes, characters, paragraphs, ZIP and XML budgets, a bounded diagnostic work budget) and strict Word package validation. An exceeded limit is ERROR, never PASS. |
| `publishing_checker/presentation.py` | Shows control and direction-formatting characters as visible escapes in reports and messages (display only). |
| `publishing_checker/cli.py`, `gui.py` | Command line and window (worker thread + queue polled with `root.after`; timers cancelled on close; 2-second input watcher; saving re-checks SHA-256). |
| `tools/gui_selftest.py` | Drives the real window (9 items). `tools/benchmark.py` times and verifies. `tools/make_example.py` rebuilds the example `.docx` files. |

To recognise a new harmless Word element, add it to `METADATA_REASONS` **with its reason** and to
the set for the position where it occurs (`BLOCK_KNOWN`, `INLINE_KNOWN`, `RUN_KNOWN`,
`GRID_KNOWN`). Never recognise by local name alone; compare full `{namespace}name` tags.

## Status (2026-10-21)

| Version | Where | Notes |
|---|---|---|
| 1.0.0 | PR #1, `main` `fcc278a` | Verified on Windows (Python 3.14.7 / Tk 9.0): 87 and later 110 tests passed with 2 expected skips; real window exercised; launcher fallback to `python` worked. |
| 1.1.0 - 1.3.1 | PRs #2-#4, `main` `54f29f5` | Linux evidence only. |
| 1.3.2 security revision | pushed directly to `main` (`c8eb674`..`c9727b6`, 2026-10-23) | Resource limits, package validation, hardened saving. README records Windows Python 3.14.7: 271 tests, 267 passed, 4 platform skips. |
| **1.3.2 combined** | PR #5 from branch `claude/brave-wozniak-fl6puf`, with `main` merged in (ready for review, not merged) | Unrecognised-content fix on top of the security revision. Release candidate, waiting for Windows verification. |

No tag or GitHub release exists for 1.1.0 or later: creating releases is refused for this session
type (HTTP 403), and publication must follow Windows verification of the exact candidate anyway.
The release ZIP is built with `git archive` from the candidate commit; its SHA-256 is given in the
pull request and the release notes (it cannot be written into the commit it is built from).

### 1.3.2 change

Fixes a false PASS on unsupported Word content found in 1.3.1:

- `w:subDoc` (a linked subdocument of a master document) was skipped silently, so a master
  document could PASS with the subdocuments' text never read. It is now an ERROR
  ("Linked subdocument") that explains how to unlink the subdocuments in Word.
- Unrecognised elements without `w:t` text (for example `w:contentPart`, newer Word elements, or
  elements from another namespace) were ignored. They are now named with their position
  ("in a paragraph", "in a table row", "in a content control between paragraphs", ...) and whether
  they contain text, and the result becomes PASS (LIMITED COVERAGE). `w:contentPart` (pen ink and
  similar) is an ERROR, as the security revision on `main` decided. Foreign elements named `p`, `r`
  or `t` are no longer read as Word paragraphs,
  runs or text. An unknown wrapper is reported even when it contains a recognised Word child; Word
  text inside it stays the "Omitted text" ERROR.
- Traversal covers the body, paragraphs, runs, tables, rows, cells, content controls, custom XML
  and alternate content, for approved sources and manuscript alike. Pictures in alternate content
  are still reported once, and fallback content is not lost.

## Commands (repository folder)

```
python3 -B -W error::ResourceWarning -m unittest discover -s tests -t .   # full suite
xvfb-run -a python3 -B tools/gui_selftest.py                              # real window (Linux, virtual display)
python3 -B tools/benchmark.py                                             # timing + correctness
python3 -B -m publishing_checker example/manifest.json example/assembled_clean.docx           # PASS, exit 0
python3 -B -m publishing_checker example/manifest.json example/assembled_with_problems.txt    # DIFFERENCES (4), exit 1
```

Build machine notes: `/usr/bin/python3.12` has Tk 8.6.14 (apt `python3-tk`, `xvfb`); Python 3.14.8
with Tk 9.0.4 comes from uv (`~/.local/bin/uv python find 3.14`). Start the virtual display with
`xvfb-run -a` in the same command as the test: a background Xvfb does not survive between
commands. On Windows: `py -3 -B -m unittest discover -s tests -t .` and `py -3 -B tools\gui_selftest.py`.

## Evidence for 1.3.2 (Linux only)

Measured 2026-10-21 on Linux 6.18 (shared cloud machine, 4 CPUs):

- Full suite, 212 tests, `-W error::ResourceWarning`: OK on Python 3.10.20, 3.11.15 and 3.13.12
  (no Tkinter; no skips) and on 3.12.3 and 3.14.8 (with Tkinter; 1 skip, the missing-Tkinter test).
- The 12 new tests in `tests/test_unrecognized_content.py` against 1.3.1 (`54f29f5`): 22 failures in
  8 test methods (each position, namespace collision and subdocument case gave an unrestricted
  PASS); the 4 control tests (ordinary Word metadata, table metadata, a picture in alternate
  content counted once, unrecognised content plus a tracked change giving ERROR) pass on both.
- Real-window self-test: 9/9 on Tk 8.6.14 (Python 3.12.3) and on Tk 9.0.4 (Python 3.14.8); longest
  pause during a 3-second check 24-25 ms.
- Examples: clean gives PASS (exit 0); problems give DIFFERENCES with findings D1-D4 (exit 1). The
  README excerpts match the report (the report wraps long lines). `example/` unchanged.
- Benchmark: all scenarios CORRECT; 1.3.1 and 1.3.2 back to back took the same time (clean book
  0.10-0.14 s, fully edited 0.55-0.67 s).
- The `WINDOWS-CHECKLIST.md` generator for the slow book was run exactly as written: 3,000
  differences in about 9 s here.

**Limitation:** no `.docx` saved by real Microsoft Word exists on the build machine. Evidence that
ordinary Word files keep their results comes from Word-like fixtures (metadata, tables, content
controls, alternate content) and the unchanged earlier suite. `WINDOWS-CHECKLIST.md` section 11
checks a file saved by real Word and a real master document.

## Remaining checks before publication (Windows, by Jason)

All of `WINDOWS-CHECKLIST.md` on the exact candidate ZIP (SHA-256 compared first): both launchers
and the inside-the-ZIP message; the test suite (212 tests, 2-4 explained skips); the real-window
self-test; native Open/Save dialogs; clipboard; save, cancel, overwrite and refusal to overwrite an
input; inputs changed after a check, during the save dialog and in the file boxes; closing during a
check; spaces/Unicode folder names in the window and on the command line; long paths (complete
PASS or clear ERROR); OneDrive online-only files online and offline (complete reading or clear
ERROR, never a silent incomplete PASS); a file saved by real Word (expect plain PASS; any
"does not recognise" note must be recorded); a real master document (expect ERROR). Then: merge,
tag and release only with Jason's approval and the platform's permissions.

## BCC (the program that calls this checker)

Not located. This session can reach only `moonj74-glitch/publishing-checker` and
`moonj74-glitch/memoir-archive`; the latter was deliberately not opened because it likely holds
personal memoir material, which the project rules exclude. No BCC code or version is known, and
BCC was not changed. What BCC must handle after 1.3.2:

- Exit 0 now also covers more PASS (LIMITED COVERAGE) results (unrecognised Word content). If BCC
  needs full coverage, it must require the last line to be exactly `RESULT: PASS`.
- A master document now gives exit 2 / `RESULT: ERROR`, which BCC must treat as "not checked".
- A BCC that matches the prefix `RESULT: PASS` treats both kinds of PASS alike.

Ask Jason for BCC's repository or its calling code to confirm which of these applies.

## Later (not in 1.3.2)

- Compare native footnotes and endnotes (now an ERROR).
- Other formats: `.doc`, `.rtf`, `.odt`, `.pdf`, `.epub`, Strict Open XML `.docx`.
- EPUB fidelity checks.
- Header and footer text comparison (now named as not checked).
- Anything the Windows verification of 1.3.2 finds (for example unrecognised elements in files
  saved by real Word).

## Working rules for AI sessions

- Develop on the designated branch; push only there. Open a PR when asked; merge only with explicit
  authorization and within repository gates. Never create a tag or release before Windows
  verification of the exact candidate.
- Commit messages end with the session's attribution lines; never put model names in the repository.
- Before claiming a result, run the suite on every available Python, the self-test on both Tk
  generations, both examples and the benchmark; report skips and what could not be run.
