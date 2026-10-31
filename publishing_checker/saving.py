"""Explicit report saves through pinned directories, never over an input."""

from contextlib import ExitStack
import os
import secrets
import stat

from .safe_directory import PinnedDirectory, validate_name
from .readers import fingerprint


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
    with os.fdopen(os.dup(fd), "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())


def _verify_inputs(expected):
    """Bounded exact revalidation owned by the publication primitive."""
    for path, digest in expected:
        if fingerprint(path) != digest:
            raise ReportSaveError('An input changed before report publication. Run the check again.')


def _hold_windows_inputs(expected, parents, stack):
    """Hold checked bytes against write/delete opens until publication ends."""
    locked = {}
    for path, _digest in expected:
        parent, leaf = os.path.split(os.path.abspath(path))
        key = os.path.normcase(parent)
        if key not in locked:
            # Pin the spelling too: no ancestor may be renamed out from under
            # the held file and replaced by an unlocked, differently named tree.
            locked[key] = stack.enter_context(PinnedDirectory(parent, deny_delete=True))
            if locked[key].identity != parents[key].identity:
                raise ReportSaveError('An input directory changed before report publication.')
        directory = locked[key]
        handle = directory.win.open(directory.win.handle, leaf, 0x81, share=1)
        stack.callback(directory.win.close, handle)
        # The regular path hash is performed while this object is held. Missing,
        # replaced or unreadable paths fail the common revalidation below.


def save_report(text: str, path: str, protected_paths: list[str], *,
                overwrite: bool = False, inputs_known: bool = True, expected_target=None,
                expected_inputs=(), extension: str = ".txt") -> str:
    """Save `text` through the same protections as a report. `extension` is
    ".txt" for reports and ".json" for a manifest saved by the manifest editor."""
    if not path or not path.strip():
        raise ReportSaveError("No report file name was given.")
    try:
        validate_name(os.path.basename(path))
    except OSError as exc:
        raise ReportSaveError(str(exc)) from exc
    target = os.path.abspath(path)
    parent, leaf = os.path.split(target)
    if os.path.splitext(leaf)[1].lower() != extension:
        raise ReportSaveError("The report must be saved as a .txt file." if extension == ".txt"
                              else f"The file must be saved as a {extension} file.")
    try:
        validate_name(leaf)
        with ExitStack() as stack:
            directory = stack.enter_context(PinnedDirectory(parent))
            directory.require_private()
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
            expected_inputs = tuple(expected_inputs)
            if any(os.path.normcase(os.path.abspath(p)) not in
                   {os.path.normcase(os.path.abspath(q)) for q in protected_paths} for p, _ in expected_inputs):
                raise ReportSaveError('Checked inputs must also be protected input paths.')
            if os.name == 'nt':
                _hold_windows_inputs(expected_inputs, parents, stack)
            _verify_inputs(expected_inputs)
            data = text.replace("\n", os.linesep).encode("utf-8")
            # New and replacement saves both remain unpublished until checked.
            name = ".publishing-check-" + secrets.token_hex(16) + ".tmp"
            fd = directory.open_new(name)
            try:
                if existing:
                    directory.prepare_replace(name, leaf, fd, existing)
                _write(fd, data)
                directory.verify_source(name, fd)
                _verify_inputs(expected_inputs)
                if existing:
                    if _identity(directory, directory.stat(leaf)) != observed:
                        raise ReportSaveError("The report target changed while saving; it was left untouched.")
                    directory.replace(name, leaf, fd, existing)
                else:
                    directory.publish_new(name, leaf, fd)
            except BaseException:
                try:
                    directory.discard(name, fd)
                except OSError:
                    pass
                raise
            finally:
                os.close(fd)
    except OSError as exc:
        raise ReportSaveError(f"Could not safely save the report: {exc}") from exc
    return target
