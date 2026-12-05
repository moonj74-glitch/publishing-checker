# AGENTS.md

Instructions for any AI coding assistant working in this repository (ChatGPT/Codex, Claude Code,
or another tool).

1. **Read `CLAUDE.md` first.** It is the source of truth for this program: what it is, the rules
   that never change (standard library only, no network, never a false PASS, inputs never
   written), the code map, the current status, and how to verify a change.
2. **Read `GPT-CLAUDE-LOG.md`** and fetch every branch before you edit. Look for commits you did
   not make. Never overwrite, revert or reformat another assistant's work without Jason's word;
   build on it.
3. **Add a dated entry to `GPT-CLAUDE-LOG.md`** when you finish: what you built or changed, the
   branch and last commit, the test results, and what you ask the other assistant or Jason to do.
4. Jason's ChatGPT conversation for this program is **"Publishing Checker - Work"** in his
   ChatGPT "Video Games" project. Claude Code works in this repository and pushes branches named
   `claude/...` so that ChatGPT can read them.
5. Do not merge into `main`, create tags or releases, or publish anything without Jason's
   explicit approval. Each version waits for his Windows verification (`WINDOWS-CHECKLIST.md`).
6. Before claiming a result, run the commands in `CLAUDE.md` ("Commands" and "Working rules"):
   the full test suite, the real-window self-test, the examples and the benchmark.
7. Tests and tools use artificial files only. Never put real manuscripts or personal files in the
   repository.
