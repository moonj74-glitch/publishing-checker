"""Load and validate the JSON manifest that lists the approved sources."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from .findings import ERROR, Finding
from .normalize import normalize
from .readers import TXT_BREAK_MODES
from .limits import bounded_read, ResourceLimit, MAX_MANIFEST_BYTES, MAX_CHAPTERS

TOP_KEYS = {"manifest_version", "title", "sources_include_heading", "txt_paragraph_breaks",
            "front_matter_source", "epub_leave_out", "approved_headers_footers", "chapters"}
MAX_LEAVE_OUT = 200
CHAPTER_KEYS = {"heading", "source", "protected"}


@dataclass
class ChapterSpec:
    number: int          # 1-based position in the manifest
    heading: str         # normalized heading text
    source: str          # path as written in the manifest
    path: str            # absolute path to the source file
    protected: bool


@dataclass
class Manifest:
    path: str
    title: str
    sources_include_heading: bool
    txt_paragraph_breaks: str
    front_matter_source: str | None
    front_matter_path: str | None
    chapters: list[ChapterSpec]
    sha256: str = ""   # fingerprint of the manifest bytes that were parsed
    size: int = -1
    # EPUB pages (spine documents) the manuscript may contain without comparing them.
    epub_leave_out: list[str] = field(default_factory=list)
    # Header/footer wording the manuscript may use; None = headers and footers are not compared.
    approved_headers_footers: list[str] | None = None

    def input_paths(self) -> list[str]:
        paths = [self.path] + [c.path for c in self.chapters]
        if self.front_matter_path:
            paths.append(self.front_matter_path)
        return paths


_SAVE_AS_UTF8 = "In Notepad use File > Save As and choose Encoding: UTF-8."
_BACKSLASH_HINT = ("Write file paths with forward slashes, for example \"sources/chapter01.txt\". "
                   "In a JSON file a single backslash \\ starts a special code (\\n, \\t ...), "
                   "so a Windows-style path must be written with double backslashes (\\\\) or, "
                   "more simply, with forward slashes.")


class _DuplicateKey(ValueError):
    pass


def _reject_duplicate_keys(pairs):
    # Plain json.loads silently keeps the last duplicate, which could e.g.
    # turn "protected": true into false without anyone noticing.
    data = {}
    for key, value in pairs:
        if key in data:
            raise _DuplicateKey(key)
        data[key] = value
    return data


def _is_absolute(p: str) -> bool:
    return os.path.isabs(p) or p.startswith(("/", "\\")) or (len(p) > 1 and p[1] == ":")


def _resolve(base_dir: str, rel: str) -> str:
    # Accept Windows-style backslashes on every platform.
    return os.path.normpath(os.path.join(base_dir, *rel.replace("\\", "/").split("/")))


def load_manifest(path: str) -> tuple[Manifest | None, list[Finding]]:
    """Return (manifest, findings). The manifest is None if it is unusable."""
    name = os.path.basename(path) or path
    errors: list[Finding] = []

    def err(message: str) -> None:
        errors.append(Finding(ERROR, "Manifest problem", f"{name}: {message}"))

    if not os.path.isfile(path):
        err(f"manifest file not found ({path}).")
        return None, errors
    try:
        raw, digest, _ = bounded_read(path, MAX_MANIFEST_BYTES)
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            err(f"is saved as UTF-16 (\"Unicode\") text. {_SAVE_AS_UTF8}")
            return None, errors
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_reject_duplicate_keys)
    except UnicodeDecodeError:
        err(f"is not valid UTF-8 text. {_SAVE_AS_UTF8}")
        return None, errors
    except json.JSONDecodeError as exc:
        hint = ""
        if "escape" in exc.msg:
            hint = " " + _BACKSLASH_HINT
        err(f"is not valid JSON (line {exc.lineno}, column {exc.colno}: {exc.msg}).{hint}")
        return None, errors
    except _DuplicateKey as exc:
        err(f'the setting "{exc}" appears twice in the same place. Keep only one.')
        return None, errors
    except (ResourceLimit, RecursionError) as exc:
        err(f"manifest exceeds safety limits ({exc}).")
        return None, errors
    except OSError as exc:
        err(f"could not be opened ({exc.strerror or exc}).")
        return None, errors

    if not isinstance(data, dict):
        err("must contain a JSON object ({ ... }) at the top level.")
        return None, errors
    for key in sorted(set(data) - TOP_KEYS):
        err(f"unknown setting '{key}'. Allowed settings: {', '.join(sorted(TOP_KEYS))}.")
    version = data.get("manifest_version")
    if type(version) is not int or version != 1:  # true and 1.0 also equal 1 in Python
        err('"manifest_version" must be 1.')
    title = data.get("title", "")
    if not isinstance(title, str):
        err('"title" must be text.')
        title = ""
    include = data.get("sources_include_heading")
    if not isinstance(include, bool):
        err('"sources_include_heading" is required and must be true or false '
            "(true = each source file starts with its chapter heading).")
    breaks = data.get("txt_paragraph_breaks", "blank_line")
    if breaks not in TXT_BREAK_MODES:
        err(f'"txt_paragraph_breaks" must be one of: {", ".join(TXT_BREAK_MODES)}.')

    base = os.path.dirname(os.path.abspath(path))
    front_rel = data.get("front_matter_source")
    front_path = None
    if front_rel is not None:
        if not isinstance(front_rel, str) or not front_rel.strip():
            err('"front_matter_source" must be a file path.')
        elif any(ord(ch) < 32 for ch in front_rel):
            err(f'"front_matter_source" contains a hidden control character. {_BACKSLASH_HINT}')
        elif _is_absolute(front_rel):
            err(f'"front_matter_source" must be relative to the manifest folder, not absolute: {front_rel}')
        else:
            front_path = _resolve(base, front_rel)

    leave_out = data.get("epub_leave_out", [])
    if not isinstance(leave_out, list) or not all(isinstance(x, str) and x.strip() for x in leave_out):
        err('"epub_leave_out" must be a list of e-book page file names, for example ["cover.xhtml"].')
        leave_out = []
    elif len(leave_out) > MAX_LEAVE_OUT:
        err(f'"epub_leave_out" can list at most {MAX_LEAVE_OUT} pages.')
        leave_out = []
    else:
        for page in leave_out:
            if any(ord(c) < 32 for c in page):
                err(f'"epub_leave_out" contains a hidden control character in "{page!r}".')
            elif leave_out.count(page) > 1:
                err(f'"epub_leave_out" lists "{page}" more than once. Keep only one.')
                break

    approved_hf = data.get("approved_headers_footers")
    if "approved_headers_footers" in data:
        if not isinstance(approved_hf, list) or not all(isinstance(x, str) and normalize(x) for x in approved_hf):
            err('"approved_headers_footers" must be a list of the exact header and footer wording, for '
                'example ["The Lighthouse Keeper", "A. Writer"]. Use [] for "no wording".')
            approved_hf = None
        elif len(approved_hf) > MAX_LEAVE_OUT:
            err(f'"approved_headers_footers" can list at most {MAX_LEAVE_OUT} entries.')
            approved_hf = None
        else:
            approved_hf = [normalize(x) for x in approved_hf]
            twice = next((x for x in approved_hf if approved_hf.count(x) > 1), None)
            if twice is not None:
                err(f'"approved_headers_footers" lists "{twice}" more than once. Keep only one.')

    chapters_raw = data.get("chapters")
    chapters: list[ChapterSpec] = []
    if not isinstance(chapters_raw, list) or not chapters_raw:
        err('"chapters" must be a non-empty list.')
        chapters_raw = []
    if len(chapters_raw) > MAX_CHAPTERS:
        err(f"at most {MAX_CHAPTERS} chapter entries are supported per check.")
        return None, errors
    seen_headings: dict[str, int] = {}
    seen_paths: dict[str, int] = {}
    if front_path:
        seen_paths[os.path.normcase(front_path)] = 0
    for i, ch in enumerate(chapters_raw, start=1):
        label = f"chapter entry {i}"
        if not isinstance(ch, dict):
            err(f"{label} must be an object with heading, source and protected.")
            continue
        for key in sorted(set(ch) - CHAPTER_KEYS):
            err(f"{label}: unknown setting '{key}'. Allowed: heading, source, protected.")
        heading = ch.get("heading")
        source = ch.get("source")
        protected = ch.get("protected", False)
        ok = True
        if not isinstance(heading, str) or not normalize(heading):
            err(f"{label}: \"heading\" must be the exact, non-empty chapter heading text.")
            ok = False
        if not isinstance(source, str) or not source.strip():
            err(f"{label}: \"source\" must be a file path relative to the manifest.")
            ok = False
        elif _is_absolute(source):
            err(f"{label}: \"source\" must be relative to the manifest folder, not absolute: {source}")
            ok = False
        elif any(ord(ch) < 32 for ch in source):
            err(f"{label}: \"source\" contains a hidden control character. {_BACKSLASH_HINT}")
            ok = False
        if not isinstance(protected, bool):
            err(f"{label}: \"protected\" must be true or false.")
            ok = False
        if not ok:
            continue
        norm_heading = normalize(heading)
        if norm_heading in seen_headings:
            err(f"{label}: heading \"{norm_heading}\" is the same as chapter entry "
                f"{seen_headings[norm_heading]}. Every heading must be unique.")
            continue
        seen_headings[norm_heading] = i
        full = _resolve(base, source)
        key = os.path.normcase(full)
        if key in seen_paths:
            other = f"chapter entry {seen_paths[key]}" if seen_paths[key] else '"front_matter_source"'
            err(f"{label}: source {source} is also used by {other}. Each chapter needs its own file.")
            continue
        seen_paths[key] = i
        chapters.append(ChapterSpec(i, norm_heading, source, full, protected))

    if errors:
        return None, errors
    return Manifest(os.path.abspath(path), title, include, breaks, front_rel, front_path, chapters,
                    digest, len(raw), list(leave_out), approved_hf), errors
