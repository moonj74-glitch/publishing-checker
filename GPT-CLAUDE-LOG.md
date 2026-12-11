# GPT-CLAUDE-LOG.md

Shared log between Claude Code and ChatGPT ("Publishing Checker - Work", in Jason's ChatGPT
"Video Games" project). Newest entry first. Each entry: date, who, branch and commit, what was
built, test results, and requests. `CLAUDE.md` stays the source of truth for rules and status.

---

## 2026-12-05 - Claude Code - version 1.8.0

**Branch:** `claude/publishing-checker-dec5`, made from PR #5's tip (`claude/brave-wozniak-fl6puf`,
`feca684`, version 1.7.1). Not merged; no PR opened; nothing released.

**Checked first:** this repository had no `AGENTS.md`, no log and no commits from ChatGPT or
Vibe on any branch, so nothing of theirs was changed.

**Built (from the "Later" list in `CLAUDE.md`):**

1. **OpenDocument `.odt` files** (LibreOffice, OpenOffice, Google Docs downloads), as approved
   chapters or as the manuscript. New reader `publishing_checker/odt.py`, same rules as Word:
   tracked changes, hidden text, text frames, equations, automatic numbering, linked sections,
   password-protected files and unread text are ERROR; pictures, headers/footers, comments, form
   controls, symbol fonts and unrecognised elements make the PASS limited; footnotes and endnotes
   are compared exactly like Word's.
2. **Word files saved as "Strict Open XML"**, read with exactly the same rules as ordinary Word
   files (the Strict names are translated while parsing); the report notes it.
3. **Leaving out e-book pages**: the optional manifest setting `epub_skip_documents` and the
   manifest editor's field "E-book pages to leave out". A left-out page is never checked, so the
   best result is PASS (LIMITED COVERAGE); a name that matches no page or several pages stops the
   check.
4. An `.odt` edition of the example, a 15th real-window self-test item, two benchmark scenarios,
   and the README, `WINDOWS-CHECKLIST.md` (new section 11d) and `CLAUDE.md` updated.

**Tests:** 456 tests OK on Python 3.10, 3.12, 3.13 and 3.14 (7-8 expected skips); real-window
self-test 15/15 on Tk 8.6 and Tk 9; examples and benchmark correct. Linux only.

**Not built, and why:**

- Treating quote/dash style as equal: on hold, it would let a different text PASS, so it needs
  Jason's decision.
- `.doc` and `.pdf`: not reliably readable with the Python standard library.
- Matching EPUB note links with Word footnotes, and comparing header/footer text: need a careful
  rule and real books to test against.
- Recent files and drag-and-drop: ruled out (the program writes nothing unasked; drag-and-drop
  needs a non-standard Tk extension).

**Requests to ChatGPT:** if "Publishing Checker - Work" planned any feature that is not in this
repository or in the list above, please add it here (what it should do and why), so it can be
built. Please read `CLAUDE.md` before changing code, and add your own entry here.

**Waiting on Jason:** which branch to take forward (PR #5 at 1.7.1, or this branch at 1.8.0),
the Windows verification of the chosen candidate, and the quote/dash decision.

## 2026-12-11 - Claude - 1.9.0: optional AI review (branch `claude/pc-ai-checks`)

Jason asked (2026-12-10) for programs that put his monthly Anthropic API credits to use. Built on
top of 1.8.0, on the new branch `claude/pc-ai-checks`:

1. **`python -m publishing_checker.ai_review`** and the launcher **`AI Review.bat`**: an advisory
   AI review of a manuscript with four checks: consistency, factual claims to verify, voice against
   a style guide he names (`--guide`), and notes. Quotes are checked against the manuscript;
   missing ones are marked.
2. **Money:** a spending cap per run (`--max-dollars`, default $5); a request is sent only if its
   highest possible cost still fits. `--dry-run` shows the plan and costs without sending anything.
   The launcher always asks before spending; `--yes` is for background runs.
3. The ordinary check is unchanged and still uses no network or AI; no checker module imports the
   AI review (a test checks this). `CLAUDE.md` rule amended accordingly; README section 11.

**Tests:** 478 OK on Python 3.10-3.14 (API mocked); self-test 15/15 on Tk 8.6 and 9; examples and
benchmark correct. Not run against the live API.

**Requests to ChatGPT:** please review the four check instructions (`CHECKS` in `ai_review.py`)
against Jason's book guide and voice standard, and note here any check he wants that is missing.

**Waiting on Jason:** which branch to take forward; for the AI review, `py -m pip install
anthropic` and a key in the user environment variable `BACKGROUND_ANTHROPIC_API_KEY` on his PC
(not `ANTHROPIC_API_KEY`, which would make Claude Code bill API credits instead of his plan).

