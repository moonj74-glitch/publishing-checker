"""Save a report only when explicitly asked, never over an input file."""

from __future__ import annotations

import os


class ReportSaveError(Exception):
    pass


def _same(a: str, b: str) -> bool:
    if os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b)):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def save_report(text: str, path: str, protected_paths: list[str], *,
                overwrite: bool = False, inputs_known: bool = True) -> str:
    """Write the report to `path` and return the absolute path written.

    Rules: the file must end in .txt; it may never be one of the input files
    (manifest, approved sources, manuscript); an existing file is replaced only
    when `overwrite` is True and every input file is known.
    """
    if not path or not path.strip():
        raise ReportSaveError("No report file name was given.")
    target = os.path.abspath(path)
    if os.path.splitext(target)[1].lower() != ".txt":
        raise ReportSaveError(f"The report must be saved as a .txt file: {target}")
    for p in protected_paths:
        if p and _same(target, p):
            raise ReportSaveError(f"Refusing to save the report over an input file: {target}")
    parent = os.path.dirname(target)
    if not os.path.isdir(parent):
        raise ReportSaveError(f"The folder does not exist: {parent}")
    if os.path.lexists(target):
        if os.path.isdir(target):
            raise ReportSaveError(f"That name is a folder: {target}")
        if not overwrite:
            raise ReportSaveError(f"A file with that name already exists and was left untouched: {target}. "
                                  "Choose another name (or explicitly allow replacing it).")
        if not inputs_known:
            raise ReportSaveError("Cannot replace an existing file because the manifest could not be read, "
                                  "so the approved source files are unknown. Choose a new file name.")
        if os.path.islink(target):
            raise ReportSaveError(f"Refusing to replace a link: {target}")
    mode = "w" if overwrite else "x"   # "x" fails instead of replacing an existing file
    try:
        with open(target, mode, encoding="utf-8", newline="") as fh:
            fh.write(text.replace("\n", os.linesep))
    except FileExistsError:
        raise ReportSaveError(f"A file with that name already exists and was left untouched: {target}")
    except OSError as exc:
        raise ReportSaveError(f"Could not save the report ({exc.strerror or exc}): {target}")
    return target
