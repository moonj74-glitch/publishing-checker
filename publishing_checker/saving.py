"""Explicit report saves through pinned directories, never over an input."""

from contextlib import ExitStack
import os
import secrets
import stat

from .safe_directory import PinnedDirectory, validate_name


class ReportSaveError(Exception):
    pass


def _identity(directory, info):
    return (directory.identity, info.st_dev, info.st_ino,
            getattr(info, 'st_size', 0), getattr(info, 'st_mtime_ns', 0))


def target_snapshot(path):
    """Observe an existing report for a separate, explicit replacement decision."""
    try:
        parent, leaf = os.path.split(os.path.abspath(path))
        with PinnedDirectory(parent) as directory:
            try:
                return _identity(directory, directory.stat(leaf))
            except FileNotFoundError:
                return None
    except OSError as exc:
        raise ReportSaveError(f"Could not safely inspect the report target: {exc}") from exc


def _write(fd, data):
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())


def save_report(text: str, path: str, protected_paths: list[str], *,
                overwrite: bool = False, inputs_known: bool = True, expected_target=None) -> str:
    if not path or not path.strip():
        raise ReportSaveError("No report file name was given.")
    try:
        validate_name(os.path.basename(path))
    except OSError as exc:
        raise ReportSaveError(str(exc)) from exc
    target = os.path.abspath(path)
    parent, leaf = os.path.split(target)
    if os.path.splitext(leaf)[1].lower() != ".txt":
        raise ReportSaveError("The report must be saved as a .txt file.")
    try:
        validate_name(leaf)
        with ExitStack() as stack:
            directory = stack.enter_context(PinnedDirectory(parent))
            try:
                existing = directory.stat(leaf)
            except FileNotFoundError:
                existing = None
            observed = _identity(directory, existing) if existing else None
            if expected_target is not None and observed != expected_target:
                raise ReportSaveError("The report target changed after replacement was confirmed.")
            if existing is not None:
                if not stat.S_ISREG(existing.st_mode) or getattr(existing, "st_file_attributes", 0) & 0x400:
                    raise ReportSaveError("Refusing to replace a link or non-regular file.")
                if not overwrite:
                    raise ReportSaveError("A file with that name already exists and was left untouched.")
                if not inputs_known:
                    raise ReportSaveError("Cannot replace a file while approved input paths are unknown.")
            # Pin input parents too. Identity + name protects missing input paths;
            # samefile additionally rejects existing hard-link aliases.
            parents = {os.path.normcase(parent): directory}
            for protected in protected_paths:
                if not protected:
                    continue
                pdir, pname = os.path.split(os.path.abspath(protected))
                key = os.path.normcase(pdir)
                pinned = parents.get(key)
                if pinned is None:
                    pinned = stack.enter_context(PinnedDirectory(pdir))
                    parents[key] = pinned
                if pinned.identity == directory.identity and os.path.normcase(pname) == os.path.normcase(leaf):
                    raise ReportSaveError("Refusing to save the report over an input file.")
                try:
                    inp = pinned.stat(pname)
                except FileNotFoundError:
                    continue
                if not stat.S_ISREG(inp.st_mode) or getattr(inp, "st_file_attributes", 0) & 0x400:
                    raise ReportSaveError("Cannot safely protect an input reached through a link or non-regular file.")
                if existing and os.path.samestat(existing, inp):
                    raise ReportSaveError("Refusing to replace a hard link to an input file.")
            data = text.replace("\n", os.linesep).encode("utf-8")
            name = ".publishing-check-" + secrets.token_hex(16) + ".tmp" if existing else leaf
            fd = directory.open_new(name)
            try:
                if existing:
                    directory.prepare_replace(name, leaf, fd, existing)
                _write(fd, data)
                fd = None
                if existing:
                    if _identity(directory, directory.stat(leaf)) != observed:
                        raise ReportSaveError("The report target changed while saving; it was left untouched.")
                    directory.replace(name, leaf)
            except BaseException:
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                try:
                    directory.unlink(name)
                except OSError:
                    pass
                raise
    except OSError as exc:
        raise ReportSaveError(f"Could not safely save the report: {exc}") from exc
    return target
