"""Timing benchmark on artificial books (run from the repository folder):

    python -B tools/benchmark.py

Builds synthetic .docx sources and manuscripts in a temporary folder (deleted
afterwards; nothing is written to the repository), runs the check and the
report, and verifies that each result is what the scenario requires.
"""

import os
import platform
import random
import shutil
import sys
import tempfile
import time
import json

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from publishing_checker.check import run_check  # noqa: E402
from publishing_checker.report import render  # noqa: E402
from tests.docx_builder import make_docx, make_docx_with_notes, note_ref, para  # noqa: E402
from tests.epub_builder import book_epub  # noqa: E402
from tests.odt_builder import book_odt  # noqa: E402

CHAPTERS, PARAS, WORDS = 40, 30, 100     # 40 x 30 x 100 = 120,000 words of body text
rnd = random.Random(1)
VOCAB = [''.join(rnd.choice("abcdefghijklmnoprstuvwy") for _ in range(rnd.randint(2, 9))) for _ in range(6000)]
COMMON = "the a and of to in she he was it that for on with as his her at by".split()


def paragraph():
    return " ".join(rnd.choice(COMMON) if rnd.random() < .4 else rnd.choice(VOCAB) for _ in range(WORDS)) + "."


def edit(text):
    w = text.split()
    w[rnd.randrange(len(w))] = rnd.choice(VOCAB)
    return " ".join(w)


def build(folder):
    os.makedirs(os.path.join(folder, "sources"))
    refrain = "Keep the lamp lit through the long night and the sea will bring the boats home again."
    book = []
    entries = []
    for c in range(CHAPTERS):
        body = [paragraph() for _ in range(PARAS)]
        body[5] = body[15] = body[25] = refrain                     # legitimately repeated paragraph
        body[6] = refrain.replace("boats", "ships")                 # near-identical variant
        heading = f"Chapter {c + 1}: Title {c + 1}"
        make_docx(os.path.join(folder, "sources", f"ch{c + 1:02}.docx"), body)
        entries.append({"heading": heading, "source": f"sources/ch{c + 1:02}.docx"})
        book.append((heading, body))
    with open(os.path.join(folder, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"manifest_version": 1, "sources_include_heading": False, "chapters": entries}, fh)
    return book


def manuscript(folder, name, book, change):
    blocks, expect = [], {"Changed passage": 0, "Missing passage": 0, "Added passage": 0}
    for heading, body in book:
        blocks.append(para(heading, "Heading1"))
        blocks.extend(change(body, expect))
    path = os.path.join(folder, name)
    make_docx(path, blocks)
    return path, expect


def unchanged(body, expect):
    return list(body)


def every_paragraph_edited(body, expect):
    expect["Changed passage"] += len(body)
    return [edit(p) for p in body]


def edited_deleted_inserted(body, expect):
    out = []
    for i, p in enumerate(body):
        if i % 10 == 3:
            expect["Missing passage"] += 1                          # deleted
            continue
        if i % 10 == 7:
            out.append(paragraph())
            expect["Added passage"] += 1                            # inserted
        out.append(edit(p))
        expect["Changed passage"] += 1
    return out


NOTES_PER_CHAPTER = 10   # 400 footnotes in the whole book


def with_note(text, number):
    return f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r>{note_ref(number)}</w:p>'


def notes_scenarios(folder, book):
    """The same book with footnotes: every 3rd paragraph of the first 30 has one."""
    sub = os.path.join(folder, "notes")
    os.makedirs(os.path.join(sub, "sources"))
    notes_text, entries = [], []
    for c, (heading, body) in enumerate(book):
        texts = [paragraph()[:300] for _ in range(NOTES_PER_CHAPTER)]
        notes_text.append(texts)
        blocks = list(body)
        for k in range(NOTES_PER_CHAPTER):
            blocks[3 * k] = with_note(body[3 * k], k + 1)
        make_docx_with_notes(os.path.join(sub, "sources", f"ch{c + 1:02}.docx"), blocks,
                             footnotes={k + 1: [texts[k]] for k in range(NOTES_PER_CHAPTER)})
        entries.append({"heading": heading, "source": f"sources/ch{c + 1:02}.docx"})
    with open(os.path.join(sub, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"manifest_version": 1, "sources_include_heading": False, "chapters": entries}, fh)

    def manuscript_with_notes(name, change_note):
        blocks, notes, number = [], {}, 0
        for c, (heading, body) in enumerate(book):
            blocks.append(para(heading, "Heading1"))
            chapter = list(body)
            for k in range(NOTES_PER_CHAPTER):
                number += 1   # numbered through the whole book, as after joining chapters
                chapter[3 * k] = with_note(body[3 * k], number)
                notes[number] = [change_note(notes_text[c][k])]
            blocks.extend(chapter)
        path = os.path.join(sub, name)
        make_docx_with_notes(path, blocks, footnotes=notes)
        return path

    total = len(book) * NOTES_PER_CHAPTER
    return os.path.join(sub, "manifest.json"), [
        (f"clean book with {total} footnotes", manuscript_with_notes("notes_clean.docx", lambda t: t),
         {"Changed passage": 0, "Missing passage": 0, "Added passage": 0}),
        (f"every one of the {total} footnotes edited",
         manuscript_with_notes("notes_edited.docx", lambda t: t + " Revised."),
         {"Changed passage": total, "Missing passage": 0, "Added passage": 0}),
    ]


def main():
    print(f"Environment: {platform.system()} {platform.release()}, Python {platform.python_version()}, "
          f"{os.cpu_count()} CPU(s)")
    folder = tempfile.mkdtemp(prefix="pc-bench-")
    try:
        book = build(folder)
        scenarios = [("clean whole book", unchanged),
                     ("every paragraph edited", every_paragraph_edited),
                     ("edited + 10% deleted + 10% inserted", edited_deleted_inserted)]
        print(f"Input: {CHAPTERS} chapters x {PARAS} paragraphs x ~{WORDS} words "
              f"(~{CHAPTERS * PARAS * WORDS:,} words), sources and manuscript as .docx; "
              "each chapter repeats one paragraph 3 times and has a near-identical variant.")
        ok_all = True
        runs = [(label, os.path.join(folder, "manifest.json")) + manuscript(
            folder, label.replace(" ", "_") + ".docx", book, change) for label, change in scenarios]
        for label, change in (("EPUB edition of the clean book", unchanged),
                              ("EPUB edition with every paragraph edited", every_paragraph_edited)):
            expect = {"Changed passage": 0, "Missing passage": 0, "Added passage": 0}
            chapters = [(heading, change(body, expect)) for heading, body in book]
            path = os.path.join(folder, label.replace(" ", "_") + ".epub")
            book_epub(path, chapters)
            runs.append((label, os.path.join(folder, "manifest.json"), path, expect))
        for label, change in (("OpenDocument edition of the clean book", unchanged),
                              ("OpenDocument edition with every paragraph edited", every_paragraph_edited)):
            expect = {"Changed passage": 0, "Missing passage": 0, "Added passage": 0}
            chapters = [(heading, change(body, expect)) for heading, body in book]
            path = os.path.join(folder, label.replace(" ", "_") + ".odt")
            book_odt(path, chapters)
            runs.append((label, os.path.join(folder, "manifest.json"), path, expect))
        notes_manifest, notes_runs = notes_scenarios(folder, book)
        runs += [(label, notes_manifest, path, expect) for label, path, expect in notes_runs]
        for label, manifest_path, path, expect in runs:
            size = os.path.getsize(path)
            t0 = time.perf_counter()
            result = run_check(manifest_path, path)
            t1 = time.perf_counter()
            report = render(result)
            t2 = time.perf_counter()
            counts = {k: sum(1 for f in result.findings if f.kind == k) for k in expect}
            # Grouped runs count once in the report; compare paragraph totals instead.
            paras = {k: 0 for k in expect}
            for f in result.findings:
                if f.kind in ("Missing passage", "Added passage"):
                    extra = 0
                    for text in (f.expected, f.actual):
                        if "(+" in text:
                            extra = int(text.rsplit("(+", 1)[1].split()[0])
                    paras[f.kind] += 1 + extra
                elif f.kind == "Changed passage":
                    paras[f.kind] += 1
            expected_status = "PASS" if not any(expect.values()) else "DIFFERENCES"
            other = sorted({f.kind for f in result.findings if f.severity != "NOTE"} - set(expect))
            ok = result.status == expected_status and paras == expect and not other
            ok_all &= ok
            print(f"- {label}: manuscript {size / 1024:.0f} KB; check {t1 - t0:.2f} s, report {t2 - t1:.2f} s "
                  f"({len(report) / 1024:.0f} KB); status {result.status}; "
                  f"paragraphs changed/missing/added {paras['Changed passage']}/{paras['Missing passage']}/"
                  f"{paras['Added passage']} (expected {expect['Changed passage']}/{expect['Missing passage']}/"
                  f"{expect['Added passage']}); {'CORRECT' if ok else 'WRONG ' + str(other)}")
        return 0 if ok_all else 1
    finally:
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
