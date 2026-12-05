"""Make or edit a manifest without writing JSON by hand (the logic behind the
manifest editor window; no Tkinter here).

A manifest is trusted by the check, so this module never decides what is
approved: the user chooses the chapter files and confirms every heading.
It only turns those choices into a valid manifest, explains what is missing,
and can *suggest* headings, which the editor marks for the user to check.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from .limits import MAX_CHAPTERS
from .manifest import load_manifest
from .normalize import normalize
from . import notes
from .readers import SUPPORTED_EXTENSIONS, TXT_BREAK_MODES, read_document

# Where a heading came from (shown in the editor).
TYPED, FROM_FILE, FROM_MANUSCRIPT = "typed", "file's first line", "manuscript - check it"


@dataclass
class ChapterDraft:
    source: str                 # absolute path to the approved chapter file
    heading: str = ""
    protected: bool = False
    origin: str = TYPED


@dataclass
class Draft:
    title: str = ""
    sources_include_heading: bool = False
    txt_paragraph_breaks: str = "blank_line"
    front_matter: str = ""      # absolute path, or "" for none
    chapters: list[ChapterDraft] = field(default_factory=list)
    # EPUB documents to leave out of the manuscript ("epub_skip_documents", 1.8.0)
    epub_skip: list[str] = field(default_factory=list)

    def input_paths(self) -> list[str]:
        return [c.source for c in self.chapters] + ([self.front_matter] if self.front_matter else [])


def load_draft(path: str) -> tuple[Draft | None, list[str]]:
    """A draft from an existing manifest, or (None, the reasons it cannot be opened)."""
    manifest, findings = load_manifest(path)
    if manifest is None:
        return None, [f.message for f in findings] or ["The manifest could not be read."]
    draft = Draft(manifest.title, manifest.sources_include_heading, manifest.txt_paragraph_breaks,
                  manifest.front_matter_path or "",
                  [ChapterDraft(c.path, c.heading, c.protected) for c in manifest.chapters],
                  list(manifest.epub_skip_documents))
    return draft, []


def parse_epub_skip(text: str) -> list[str]:
    """E-book file names typed in the editor, separated by commas (blank parts ignored)."""
    return [part.strip().replace("\\", "/") for part in text.split(",") if part.strip()]


def _relative(path: str, folder: str) -> str | None:
    try:
        rel = os.path.relpath(path, folder)
    except ValueError:          # another drive on Windows
        return None
    return rel.replace(os.sep, "/")


def problems(draft: Draft, manifest_path: str | None) -> list[str]:
    """Everything that stops the draft from being saved, in plain words.
    `manifest_path` may be None before a file name is chosen."""
    found = []
    if not draft.chapters:
        found.append("Add at least one chapter file.")
    if len(draft.chapters) > MAX_CHAPTERS:
        found.append(f"A manifest can list at most {MAX_CHAPTERS} chapters.")
    seen_headings: dict[str, int] = {}
    seen_files: dict[str, str] = {}
    folder = os.path.dirname(os.path.abspath(manifest_path)) if manifest_path else None
    entries = [("front matter", draft.front_matter)] if draft.front_matter else []
    entries += [(f"chapter {n}", c.source) for n, c in enumerate(draft.chapters, start=1)]
    for what, path in entries:
        ext = os.path.splitext(path)[1].lower()
        if ext not in SUPPORTED_EXTENSIONS:
            found.append(f"The {what} file must be .docx, .odt, .txt or .epub: {os.path.basename(path)}")
        elif not os.path.isfile(path):
            found.append(f"The {what} file no longer exists: {path}")
        key = os.path.normcase(os.path.abspath(path))
        if key in seen_files:
            found.append(f"The same file is used twice ({seen_files[key]} and {what}): {os.path.basename(path)}")
        seen_files.setdefault(key, what)
        if folder is not None and _relative(path, folder) is None:
            found.append(f"The {what} file is on a different drive from the manifest. Save the manifest on "
                         f"the same drive as the chapter files: {path}")
    for n, chapter in enumerate(draft.chapters, start=1):
        heading = normalize(chapter.heading)
        if not heading:
            found.append(f"Chapter {n} has no heading. Type it exactly as it appears in the manuscript.")
            continue
        if heading in seen_headings:
            found.append(f"Chapters {seen_headings[heading]} and {n} have the same heading \"{heading}\". "
                         "Every heading must be different.")
        seen_headings.setdefault(heading, n)
    if draft.txt_paragraph_breaks not in TXT_BREAK_MODES:
        found.append("Unknown paragraph setting for .txt files.")
    seen_skip = set()
    for name in draft.epub_skip:
        if any(ord(ch) < 32 for ch in name) or name.startswith(("/", "\\")) or ".." in name.replace("\\", "/").split("/"):
            found.append(f"E-book pages to leave out: \"{name}\" is not a file name inside the e-book.")
        elif name in seen_skip:
            found.append(f"E-book pages to leave out: \"{name}\" is listed twice.")
        seen_skip.add(name)
    if len(draft.epub_skip) > 100:
        found.append("E-book pages to leave out: at most 100 files.")
    return found


def to_json(draft: Draft, manifest_path: str) -> str:
    """The manifest text (raises ValueError if the draft has problems)."""
    issues = problems(draft, manifest_path)
    if issues:
        raise ValueError(issues[0])
    folder = os.path.dirname(os.path.abspath(manifest_path))
    data: dict = {"manifest_version": 1}
    if draft.title.strip():
        data["title"] = normalize(draft.title)
    data["sources_include_heading"] = draft.sources_include_heading
    if draft.txt_paragraph_breaks != "blank_line":
        data["txt_paragraph_breaks"] = draft.txt_paragraph_breaks
    if draft.front_matter:
        data["front_matter_source"] = _relative(draft.front_matter, folder)
    if draft.epub_skip:
        data["epub_skip_documents"] = list(draft.epub_skip)
    data["chapters"] = [{"heading": normalize(c.heading), "source": _relative(c.source, folder),
                         "protected": bool(c.protected)} for c in draft.chapters]
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _paragraphs(path: str, breaks: str) -> list[str] | None:
    result = read_document(path, os.path.basename(path), breaks)
    if result.paragraphs is None:
        return None
    return [p.text for p in result.paragraphs]


def suggest_headings(draft: Draft, manuscript: str = "") -> dict[int, tuple[str, str]]:
    """Suggested headings for chapters that have none: {index: (heading, origin)}.

    With "each chapter file starts with its heading", the suggestion is the
    file's first paragraph. Otherwise, if a manuscript is given, it is the
    manuscript paragraph just before the chapter's first approved paragraph.
    Suggestions are never applied silently: the editor shows them as
    suggested, for the user to compare with the approved list.
    """
    wanted = [i for i, c in enumerate(draft.chapters) if not normalize(c.heading)]
    if not wanted:
        return {}
    suggestions: dict[int, tuple[str, str]] = {}
    if draft.sources_include_heading:
        for i in wanted:
            paras = _paragraphs(draft.chapters[i].source, draft.txt_paragraph_breaks)
            if paras:
                suggestions[i] = (notes.plain(paras[0]), FROM_FILE)
        return suggestions
    if not manuscript or not os.path.isfile(manuscript):
        return {}
    book = _paragraphs(manuscript, draft.txt_paragraph_breaks)
    if not book:
        return {}
    position = 0
    for i, chapter in enumerate(draft.chapters):
        paras = _paragraphs(chapter.source, draft.txt_paragraph_breaks)
        if not paras:
            continue
        try:
            start = book.index(paras[0], position)
        except ValueError:
            continue
        if i in wanted and start > 0:
            suggestions[i] = (notes.plain(book[start - 1]), FROM_MANUSCRIPT)
        position = start + len(paras)
    return suggestions
